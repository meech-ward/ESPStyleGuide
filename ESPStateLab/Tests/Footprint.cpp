#include <recording/recorder.hpp>

// Object symbols let us inspect the target ABI without running any firmware.
extern "C" {
unsigned char reading_bytes[sizeof(recording::Reading)];
unsigned char two_slot_bytes[sizeof(recording::Recorder<2>)];
unsigned char three_slot_bytes[sizeof(recording::Recorder<3>)];
unsigned char full_block_bytes[sizeof(recording::Recorder<32>)];
}
