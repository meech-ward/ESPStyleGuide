# Support request for Seeed or Quectel

**Subject — Canadian board configuration for FGH100MHAAMD on Seeed HaLow for XIAO**

We are evaluating Canadian support for two Seeed HaLow expansion boards with XIAO ESP32-S3 hosts. The photographed module is marked Quectel FGH100M-H, ordering code `FGH100MHAAMD`. Is this exact module and carrier combination supported for Canadian operation? If so, could you provide the approved board file and matching firmware release, the applicable Canadian certification identifier and integration instructions including antenna type, impedance and gain limits? If a different ordering code or carrier is needed, which one do you recommend?

We used the Seeed MM6108 profile with Morse Micro esp-halow 2.14.3-esp32-1, MM-IoT-SDK revision `4c1df889` and the community ESP-IDF 6 port on ESP-IDF 6.1.1. The radio files are unmodified. Both hosts read MM6108 ID `0x00000306`, passed the SPI bulk integrity check and passed the porting assistant’s firmware and BCF checks.

With country `CA`, the host finds 48 channels. Both the station and AP fail inside `morse_bcf_load_mbin` on every boot before provisioning. It reports `Unable to find regdom section for 'CA'`. The converted BCF has region tags `AU EU IN JP KR NZ SG US`.

| File | SHA-256 |
| --- | --- |
| `mm6108.mbin` | `acdbdf4baaa6795cd333093c5da769b688a45402117f4f4a66f393060518dbb1` |
| `bcf_fgh100mhaamd.bin` | `55089af7d08597a16ddd4002ca4b23f24729aa5bd0f1b75b6e04bc5270d23ba6` |
| Converted `bcf_fgh100mhaamd.bin.mbin` | `9553cadb5b79d3606a6df40b20d66af2bb9f5896af34510f248c1d798f54f765` |

At a US test location, the same board file and transceiver firmware loaded with country `US`. We have not substituted another module’s calibration data.

---

Optional attachments for the sender are the [station error](results/sense-ca-1.txt), [AP error](results/plus-ca-1.txt) and [diagnostic block](results/plus-1.txt).
