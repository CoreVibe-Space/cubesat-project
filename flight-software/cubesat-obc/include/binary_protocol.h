/**
 * @file binary_protocol.h
 * @brief Binary protocol implementation for OBC communication
 * 
 * Protocol structure:
 *   [SYNC] [SEQ] [LEN] [TYPE] [PAYLOAD...] [CRC16]
 *   1 byte   1    1     1     N          2
 * 
 * SYNC: 0xEB (magic byte for frame detection)
 * SEQ:  Sequence number (0-255)
 * LEN:  Payload length (0-255)
 * TYPE: Packet type (see packet_type_t)
 * PAYLOAD: Binary payload
 * CRC16: CRC-16 CCITT over TYPE + PAYLOAD
 */

#ifndef BINARY_PROTOCOL_H
#define BINARY_PROTOCOL_H

#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>

/* Protocol constants */
#define BINARY_SYNC_BYTE    0xEB
#define BINARY_MAX_PAYLOAD  256
#define BINARY_HEADER_SIZE 4
#define BINARY_CRC_SIZE    2
#define BINARY_MAX_PACKET  (BINARY_HEADER_SIZE + BINARY_MAX_PAYLOAD + BINARY_CRC_SIZE)

/* Packet types */
typedef enum {
    PKT_TELEMETRY     = 0x01,
    PKT_COMMAND       = 0x02,
    PKT_ACK           = 0x03,
    PKT_NACK          = 0x04,
    PKT_HOUSEKEEPING  = 0x05,
    PKT_HEARTBEAT     = 0x06,
    PKT_SYNC          = 0x07,
    PKT_ERROR_REPORT  = 0x08
} packet_type_t;

/* Command IDs */
typedef enum {
    CMD_ECHO          = 1,
    CMD_REBOOT        = 2,
    CMD_SET_MODE      = 3,
    CMD_PAYLOAD_CAPTURE = 4,
    CMD_GET_PARAM     = 5,
    CMD_SET_PARAM     = 6
} cmd_id_t;

/* Flight modes (matching flight_mode.h) */
typedef enum {
    FM_BOOT          = 0,
    FM_SAFE          = 1,
    FM_DETUMBLE      = 2,
    FM_NOMINAL       = 3,
    FM_DIAGNOSTIC    = 4,
    FM_PAYLOAD       = 5
} flight_mode_t;

/* Energy states */
typedef enum {
    ENERGY_NOMINAL   = 0,
    ENERGY_LOW       = 1,
    ENERGY_CRITICAL  = 2,
    ENERGY_EMERGENCY = 3
} energy_state_t;

/* Telemetry packet structure (36 bytes) */
typedef struct __attribute__((packed)) {
    uint32_t timestamp_ms;
    float attitude[3];     /* roll, pitch, yaw [rad] */
    float rates[3];        /* p, q, r [rad/s] */
    float temp;           /* temperature [°C] */
    uint8_t flags;         /* validity + energy state */
} binary_telemetry_t;

/* Command packet structure */
typedef struct __attribute__((packed)) {
    uint8_t cmd_id;
    uint32_t param;
    uint8_t data[32];
} binary_command_t;

/* ACK packet structure */
typedef struct __attribute__((packed)) {
    uint8_t acked_seq;
    uint8_t status;        /* 0 = ACK, non-zero = error code */
} binary_ack_t;

/* Generic packet buffer */
typedef struct {
    uint8_t seq;
    packet_type_t type;
    uint8_t length;
    uint8_t payload[BINARY_MAX_PAYLOAD];
} binary_packet_t;

/* CRC16-CCITT (x^16 + x^12 + x^5 + 1) */
uint16_t binary_crc16(const uint8_t *data, size_t len);

/* Parse incoming bytes - returns packet or NULL */
bool binary_parse_byte(uint8_t byte, binary_packet_t *out_packet);

/* Encode packet to bytes - returns number of bytes written */
size_t binary_encode(const binary_packet_t *packet, uint8_t *out_buffer, size_t buffer_size);

/* Decode packet from bytes */
bool binary_decode(const uint8_t *data, size_t len, binary_packet_t *out_packet);

/* Send ACK/NACK response */
void binary_send_ack(uint8_t acked_seq, uint8_t status);

/* Handle received command */
void binary_handle_command(const binary_command_t *cmd);

/* Initialize binary protocol parser */
void binary_protocol_init(void);

#endif /* BINARY_PROTOCOL_H */