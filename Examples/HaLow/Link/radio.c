// Keep the vendor's C initializers and callback types at this boundary.
#include "radio.h"
#include "mmhalow.h"

#include <stdio.h>
#include <string.h>
#include <lwip/inet.h>
#include <sdkconfig.h>

static esp_netif_t *netif;

const char *radio_address(void)
{
#ifdef CONFIG_HALOW_AP_MODE
    return BENCH_AP_ADDRESS;
#else
    return BENCH_STATION_ADDRESS;
#endif
}

// Limit both normal traffic and hardware scans. The scan code reads each
// channel's EIRP directly. Preserve the vendor's other limits and country.
// The SDK keeps these pointers after mmwlan_set_channel_list returns.
static esp_err_t select_bench_channels(const struct mmwlan_s1g_channel_list *source)
{
    static struct mmwlan_s1g_channel_list selected;
    static struct mmwlan_s1g_channel channels[3];
    unsigned seen = 0;
    for (unsigned i = 0; i < source->num_channels; ++i) {
        const struct mmwlan_s1g_channel *ch = source->channels + i;
        unsigned slot;
        if (ch->centre_freq_hz == 914500000 && ch->bw_mhz == 1 && ch->s1g_chan_num == 25) {
            slot = 0;
        } else if (ch->centre_freq_hz == 915500000 && ch->bw_mhz == 1 && ch->s1g_chan_num == 27) {
            slot = 1;
        } else if (ch->centre_freq_hz == 915000000 && ch->bw_mhz == 2 &&
                   ch->s1g_chan_num == 26 && ch->global_operating_class == 69) {
            slot = 2;
        } else {
            continue;
        }
        if (seen & (1u << slot)) {
            return ESP_ERR_INVALID_ARG;
        }
        seen |= 1u << slot;
        channels[slot] = *ch;
        if (ch->max_tx_eirp_dbm > 5) {
            channels[slot].max_tx_eirp_dbm = 5;
        }
    }
    if (seen != 7) {
        return ESP_ERR_NOT_FOUND;
    }
    selected = *source;
    selected.num_channels = 3;
    selected.channels = channels;
    return mmwlan_set_channel_list(&selected) == MMWLAN_SUCCESS ? ESP_OK : ESP_FAIL;
}

esp_err_t radio_boot(void)
{
    const char *region = CONFIG_HALOW_COUNTRY_CODE;
    if (strcmp(region, "US") != 0 && strcmp(region, "CA") != 0) {
        return ESP_ERR_INVALID_ARG;
    }
    const struct mmwlan_s1g_channel_list *channels =
        mmwlan_lookup_regulatory_domain(get_regulatory_db(), region);
    if (!channels || memcmp(channels->country_code, region, 2)) {
        return ESP_ERR_NOT_FOUND;
    }
    printf("LINK country=%s channels=%u\n", region, (unsigned)channels->num_channels);
    // This also loads the board-specific radio data. A channel table on the
    // host is insufficient. Never fall back to another module or country.
    esp_err_t err = mmhalow_init(NULL);
    if (err != ESP_OK) {
        printf("LINK mmhalow_init=%d\n", err);
        return err;
    }
    struct mmwlan_version version = {0};
    if (mmwlan_get_version(&version) != MMWLAN_SUCCESS || !version.morse_fw_version[0]) {
        return ESP_ERR_INVALID_RESPONSE;
    }
    printf("LINK chip=0x%08lx fw=%s lib=%s\n", (unsigned long)version.morse_chip_id,
           version.morse_fw_version, version.morselib_version);
    // The vendor init boots to read the firmware version. Release the idle
    // interface before narrowing the channel list. Enabling either role
    // later starts the transceiver again.
    if (mmwlan_shutdown() != MMWLAN_SUCCESS) {
        return ESP_FAIL;
    }
    err = select_bench_channels(channels);
    if (err != ESP_OK) {
        printf("LINK channels_error=%d\n", err);
        return err;
    }
    const enum mmwlan_status power = mmwlan_override_max_tx_power(5);
    if (power != MMWLAN_SUCCESS) {
        printf("LINK power_error=%d\n", (int)power);
        return ESP_FAIL;
    }
    // The pinned port uses ESP_NETIF_DEFAULT_WIFI_STA() for both roles.
    netif = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    if (!netif) {
        return ESP_ERR_NOT_FOUND;
    }
    err = esp_netif_dhcpc_stop(netif);
    if (err != ESP_OK && err != ESP_ERR_ESP_NETIF_DHCP_ALREADY_STOPPED) {
        return err;
    }
    esp_netif_ip_info_t addr = {0};
    addr.ip.addr = inet_addr(radio_address());
    addr.netmask.addr = inet_addr("255.255.255.0");
    err = esp_netif_set_ip_info(netif, &addr);
    if (err == ESP_OK) {
        printf("LINK initialized country=%s channels=25,27,26 max_dbm=5 provisioned=0\n", region);
    }
    return err;
}

int radio_enable(const char *ssid, const char *password)
{
#ifdef CONFIG_HALOW_AP_MODE
    static struct mmwlan_ap_args args = MMWLAN_AP_ARGS_INIT;
#else
    static struct mmwlan_sta_args args = MMWLAN_STA_ARGS_INIT;
#endif
    const size_t name_len = strlen(ssid);
    const size_t key_len = strlen(password);
    if (!netif || !name_len || name_len > sizeof(args.ssid) ||
        key_len < 8 || key_len > 63 || key_len >= sizeof(args.passphrase)) {
        return -1;
    }
    memcpy(args.ssid, ssid, name_len);
    args.ssid_len = name_len;
    memcpy(args.passphrase, password, key_len + 1);
    args.passphrase_len = key_len;
    args.security_type = MMWLAN_SAE;
    args.pmf_mode = MMWLAN_PMF_REQUIRED;
#ifdef CONFIG_HALOW_AP_MODE
    args.max_stas = 1;
    args.s1g_chan_num = 26;
    args.op_class = 69;
    // Synchronous AP startup completes before we return. The pinned
    // adapter's legacy link callback is STA-only. Bring up the netif with
    // the actual AP address, which may differ from the default STA MAC.
    const enum mmwlan_status status = mmwlan_ap_enable(&args);
    if (status != MMWLAN_SUCCESS) {
        return (int)status;
    }
    uint8_t bssid[MMWLAN_MAC_ADDR_LEN];
    if (mmwlan_ap_get_bssid(bssid) != MMWLAN_SUCCESS ||
        esp_netif_set_mac(netif, bssid) != ESP_OK) {
        (void)mmwlan_ap_disable();
        return ESP_FAIL;
    }
    esp_netif_action_connected(netif, NULL, 0, NULL);
    return 0;
#else
    return (int)mmwlan_sta_enable(&args, NULL);
#endif
}

bool radio_ready(void)
{
#ifndef CONFIG_HALOW_AP_MODE
    if (mmwlan_get_sta_state() != MMWLAN_STA_CONNECTED) {
        return false;
    }
#endif
    return netif && esp_netif_is_netif_up(netif);
}
