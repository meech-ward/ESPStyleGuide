#include "little_fs.hpp"

#include <algorithm>
#include <charconv>
#include <cinttypes>
#include <cstdio>
#include <string_view>

namespace offline {
namespace {

using Name = std::array<char, 10>;

Name filename(std::uint32_t index) {
    Name name{};
    std::snprintf(name.data(), name.size(), "q%08" PRIx32, index);
    return name;
}

constexpr std::uint8_t cursor = 1;
constexpr std::uint8_t version = 2;
constexpr std::array<char, 4> format{'F', 'I', 'F', '1'};

Error failure(int status) {
    return status == LFS_ERR_CORRUPT ? Error::corrupt : Error::io;
}

}  // namespace

LittleFs::~LittleFs() { close(); }

void LittleFs::close() {
    if (mounted_) {
        // No outstanding files or heap buffers. unmount only deinitializes lfs.
        lfs_unmount(&fs_);
        mounted_ = false;
    }
}

std::unexpected<Error> LittleFs::stop(Error error) {
    // A failed write may already be durable. Reconstruct before further work.
    close();
    return std::unexpected(error);
}

Status LittleFs::mount() {
    partition_ = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, static_cast<esp_partition_subtype_t>(0x40), "outbox");
    if (!partition_ || partition_->address != 0x320000 || partition_->size != 64 * sector ||
        partition_->erase_size != sector || partition_->encrypted || partition_->readonly) {
        return std::unexpected(Error::unavailable);
    }

    config_.context = this;
    config_.read = [](const lfs_config* cfg, lfs_block_t block, lfs_off_t offset, void* data, lfs_size_t size) {
        const auto& self = *static_cast<LittleFs*>(cfg->context);
        const auto status = esp_partition_read(self.partition_, block * sector + offset, data, size);
        return status == ESP_OK ? 0 : LFS_ERR_IO;
    };
    config_.prog = [](const lfs_config* cfg, lfs_block_t block, lfs_off_t offset, const void* data, lfs_size_t size) {
        auto& self = *static_cast<LittleFs*>(cfg->context);
        if (esp_partition_write(self.partition_, block * sector + offset, data, size) != ESP_OK) {
            return int{LFS_ERR_IO};
        }
        self.metrics_.programmed_bytes += size;
        return 0;
    };
    config_.erase = [](const lfs_config* cfg, lfs_block_t block) {
        auto& self = *static_cast<LittleFs*>(cfg->context);
        if (esp_partition_erase_range(self.partition_, block * sector, sector) != ESP_OK) {
            return int{LFS_ERR_IO};
        }
        ++self.metrics_.erases;
        return 0;
    };
    config_.sync = [](const lfs_config*) { return 0; };  // Synchronous partition operations.
    config_.block_size = sector;
    config_.block_count = partition_->size / sector;
    config_.block_cycles = 100;
    config_.prog_size = 16;
    config_.read_size = 16;
    config_.cache_size = sizeof(reads_);
    config_.lookahead_size = sizeof(lookahead_);
    config_.read_buffer = reads_;
    config_.prog_buffer = writes_;
    config_.lookahead_buffer = lookahead_;
    file_config_.buffer = file_;

    auto result = lfs_mount(&fs_, &config_);
    const bool fresh = result == LFS_ERR_CORRUPT;
    if (fresh) {
        // An unreadable filesystem alone never authorizes erasing existing bytes.
        for (unsigned offset = 0; offset < partition_->size; offset += sizeof(reads_)) {
            if (esp_partition_read(partition_, offset, reads_, sizeof(reads_)) != ESP_OK) {
                return std::unexpected(Error::io);
            }
            if (std::ranges::any_of(reads_, [](auto b) { return b != std::byte{0xff}; })) {
                return std::unexpected(Error::corrupt);
            }
        }
        result = lfs_format(&fs_, &config_);
        if (!result) {
            result = lfs_mount(&fs_, &config_);
        }
    }
    if (result) {
        return std::unexpected(failure(result));
    }
    mounted_ = true;
    if (fresh && lfs_setattr(&fs_, "/", version, format.data(), format.size())) {
        return stop(Error::io);
    }
    auto tag = format;
    result = lfs_getattr(&fs_, "/", version, tag.data(), tag.size());
    if (result != int(tag.size()) || tag != format) {
        return stop(result == LFS_ERR_IO ? Error::io : Error::corrupt);
    }
    return {};
}

Status LittleFs::open() {
    if (mounted_) {
        return std::unexpected(Error::unavailable);
    }
    head_ = first_ = count_ = 0;
    if (const auto status = mount(); !status) {
        return status;
    }
    if (const auto status = scan(); !status) {
        return stop(status.error());
    }
    return {};
}

Status LittleFs::scan() {
    lfs_dir_t directory{};
    if (const auto result = lfs_dir_open(&fs_, &directory, "/"); result) {
        return std::unexpected(failure(result));
    }
    struct CloseDirectory {
        lfs_t* fs;
        lfs_dir_t* dir;
        ~CloseDirectory() { lfs_dir_close(fs, dir); }
    } guard{&fs_, &directory};

    // Files are sorted by fixed-width number. Only the head may have an
    // acknowledged prefix. Only the tail may be short, including zero bytes
    // if power failed between file creation and the first successful close.
    lfs_info info{};
    std::uint32_t files{};
    int result{};
    while ((result = lfs_dir_read(&fs_, &directory, &info)) > 0) {
        const std::string_view name = info.name;
        if (name == "." || name == "..") {
            continue;
        }
        if (info.type != LFS_TYPE_REG || name.size() != 9 || name.front() != 'q' ||
            info.size % sizeof(Block) || info.size > per_file * sizeof(Block)) {
            return std::unexpected(Error::corrupt);
        }
        if (!files) {
            const auto end = name.data() + name.size();
            if (std::from_chars(name.data() + 1, end, head_, 16).ptr != end) {
                return std::unexpected(Error::corrupt);
            }
        }
        if (name != filename(head_ + files).data() || first_ + count_ != files * per_file) {
            return std::unexpected(Error::corrupt);
        }
        std::uint8_t skip{};
        const auto attr = lfs_getattr(&fs_, info.name, cursor, &skip, 1);
        if (attr != LFS_ERR_NOATTR && attr != 1) {
            return std::unexpected(attr == LFS_ERR_IO ? Error::io : Error::corrupt);
        }
        const unsigned entries = info.size / sizeof(Block);
        if (skip && (files || skip >= entries)) {
            return std::unexpected(Error::corrupt);
        }
        if (skip) {
            first_ = skip;
        }
        if (auto data = read(info.name, skip, entries - skip); !data) {
            return std::unexpected(data.error());
        }
        count_ += entries - skip;
        if (count_ > capacity()) {
            return std::unexpected(Error::corrupt);
        }
        ++files;
    }
    if (result < 0) {
        return std::unexpected(failure(result));
    }
    return {};
}

Next LittleFs::read(const char* name, unsigned first, unsigned count) {
    lfs_file_t file{};
    if (const auto result = lfs_file_opencfg(&fs_, &file, name, LFS_O_RDONLY, &file_config_); result) {
        return std::unexpected(failure(result));
    }
    Next value{};
    const auto offset = static_cast<lfs_soff_t>(first * sizeof(Block));
    if (lfs_file_seek(&fs_, &file, offset, LFS_SEEK_SET) != offset) {
        value = std::unexpected(Error::io);
    }
    for (unsigned i = 0; value && i < count; ++i) {
        Block block;
        const auto bytes = lfs_file_read(&fs_, &file, block.data(), block.size());
        if (bytes != int(block.size())) {
            value = std::unexpected(bytes < 0 ? failure(bytes) : Error::corrupt);
        } else if (const auto sample = decode(block)) {
            value = *sample;
        } else {
            value = std::unexpected(Error::corrupt);
        }
    }
    if (const auto result = lfs_file_close(&fs_, &file); result) {
        return std::unexpected(failure(result));
    }
    return value;
}

Next LittleFs::oldest() {
    if (!mounted_) {
        return std::unexpected(Error::unavailable);
    }
    if (!count_) {
        return std::nullopt;
    }
    auto value = read(filename(head_).data(), first_, 1);
    if (!value) {
        return stop(value.error());
    }
    return value;
}

Status LittleFs::append(const Sample& sample) {
    if (!mounted_) {
        return std::unexpected(Error::unavailable);
    }
    if (!valid(sample)) {
        return std::unexpected(Error::invalid);
    }
    if (count_ == capacity()) {
        return std::unexpected(Error::full);
    }
    const auto tail = (first_ + count_) / per_file;
    if (tail > UINT32_MAX - head_) {
        return std::unexpected(Error::full);
    }
    const auto path = filename(head_ + tail);
    lfs_file_t file{};
    const int flags = LFS_O_WRONLY | LFS_O_APPEND | LFS_O_CREAT;
    if (const auto status = lfs_file_opencfg(&fs_, &file, path.data(), flags, &file_config_); status) {
        return stop(failure(status));
    }
    const auto block = encode(sample);
    const auto length = lfs_file_write(&fs_, &file, block.data(), block.size());
    const auto closed = lfs_file_close(&fs_, &file);
    if (length != int(block.size()) || closed) {
        return stop(failure(closed ? closed : length));
    }
    ++count_;
    return {};
}

Status LittleFs::acknowledge(Id id) {
    const auto record = oldest();
    if (!record) {
        return std::unexpected(record.error());
    }
    if (!*record || (**record).id() != id) {
        return std::unexpected(Error::stale);
    }
    const auto path = filename(head_);
    const auto next = static_cast<std::uint8_t>(first_ + 1);
    const bool done = count_ == 1 || next == per_file;
    const auto result = done ? lfs_remove(&fs_, path.data()) : lfs_setattr(&fs_, path.data(), cursor, &next, 1);
    if (result) {
        return stop(failure(result));
    }
    --count_;
    first_ = done ? 0 : next;
    if (done) {
        ++head_;
    }
    return {};
}

}  // namespace offline
