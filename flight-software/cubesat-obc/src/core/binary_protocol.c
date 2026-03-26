/**
 * @file binary_protocol.c
 * @brief Binary protocol implementation for OBC communication
 */

#include "binary_protocol.h"
#include "system_state.h"
#include "data_layer.h"
#include "flight_mode.h"
#include "command_task.h"
#include <stdio.h>
#include <string.h>

/* Parser state machine */
typedef enum {
    STATE_SYNC,
    STATE_SEQ,
    STATE_LEN,
    STATE_TYPE,
    STATE_PAYLOAD,
    STATE_CRC
} parser_state_t;

static struct {
    parser_state_t state;
    uint8_t seq;
    uint8_t length;
    packet_type_t type;
    uint8_t payload[BINARY_MAX_PAYLOAD];
    uint8_t pos;
    uint16_t computed_crc;
    uint8_t rx_buffer[BINARY_MAX_PACKET];
    uint8_t rx_count;
} _parser = {
    .state = STATE_SYNC,
    .rx_count = 0
};

static uint8_t _next_seq = 0;

/* External UART functions (implemented in pico_usart.c) */
extern int usart_write(const uint8_t *data, size_t len);

/**
 * CRC16-CCITT implementation
 * Polynomial: 0x1021, Initial: 0xFFFF
 */
uint16_t binary_crc16(const uint8_t *data, size_t len)
{
    uint16_t crc = 0xFFFF;
    
    for (size_t i = 0; i < len; i++)
    {
        crc ^= (uint16_t)data[i] << 8;
        for (int j = 0; j < 8; j++)
        {
            if (crc & 0x8000)
            {
                crc = (crc << 1) ^ 0x1021;
            }
            else
            {
                crc <<= 1;
            }
            crc &= 0xFFFF;
        }
    }
    
    return crc;
}

/**
 * Process a single incoming byte
 * Returns true when a complete packet is ready
 */
bool binary_parse_byte(uint8_t byte, binary_packet_t *out_packet)
{
    if (out_packet == NULL)
    {
        return false;
    }
    
    switch (_parser.state)
    {
        case STATE_SYNC:
            if (byte == BINARY_SYNC_BYTE)
            {
                _parser.rx_count = 0;
                _parser.rx_buffer[_parser.rx_count++] = byte;
                _parser.state = STATE_SEQ;
            }
            break;
            
        case STATE_SEQ:
            _parser.seq = byte;
            _parser.rx_buffer[_parser.rx_count++] = byte;
            _parser.state = STATE_LEN;
            break;
            
        case STATE_LEN:
            _parser.length = byte;
            _parser.rx_buffer[_parser.rx_count++] = byte;
            
            if (_parser.length > BINARY_MAX_PAYLOAD)
            {
                /* Invalid length, reset */
                _parser.state = STATE_SYNC;
                return false;
            }
            
            if (_parser.length == 0)
            {
                _parser.state = STATE_TYPE;
            }
            else
            {
                _parser.pos = 0;
                _parser.state = STATE_PAYLOAD;
            }
            break;
            
        case STATE_TYPE:
            _parser.type = (packet_type_t)byte;
            _parser.rx_buffer[_parser.rx_count++] = byte;
            
            if (_parser.length == 0)
            {
                _parser.computed_crc = binary_crc16(&_parser.rx_buffer[1], 3);
                _parser.state = STATE_CRC;
            }
            else
            {
                _parser.state = STATE_PAYLOAD;
            }
            break;
            
        case STATE_PAYLOAD:
            _parser.payload[_parser.pos++] = byte;
            _parser.rx_buffer[_parser.rx_count++] = byte;
            
            if (_parser.pos >= _parser.length)
            {
                _parser.computed_crc = binary_crc16(&_parser.rx_buffer[1], 3 + _parser.length);
                _parser.state = STATE_CRC;
            }
            break;
            
        case STATE_CRC:
            /* Store CRC bytes and validate */
            {
                uint16_t received_crc = byte;
                if (_parser.rx_count > _parser.pos + 1)
                {
                    received_crc = (uint16_t)_parser.rx_buffer[_parser.rx_count - 1] | 
                                   ((uint16_t)_parser.rx_buffer[_parser.rx_count - 2] << 8);
                }
                
                /* Check if we have both CRC bytes */
                if (_parser.rx_count >= BINARY_HEADER_SIZE + _parser.length + 2)
                {
                    uint16_t packet_crc = (_parser.rx_buffer[_parser.rx_count - 2] << 8) | 
                                          _parser.rx_buffer[_parser.rx_count - 1];
                    
                    if (packet_crc == _parser.computed_crc)
                    {
                        /* Valid packet */
                        out_packet->seq = _parser.seq;
                        out_packet->type = _parser.type;
                        out_packet->length = _parser.length;
                        memcpy(out_packet->payload, _parser.payload, _parser.length);
                        
                        _parser.state = STATE_SYNC;
                        return true;
                    }
                    else
                    {
                        /* CRC mismatch */
                        printf("[BIN] CRC error\n");
                    }
                }
                
                _parser.state = STATE_SYNC;
            }
            break;
    }
    
    return false;
}

/**
 * Encode packet to buffer
 */
size_t binary_encode(const binary_packet_t *packet, uint8_t *out_buffer, size_t buffer_size)
{
    if (packet == NULL || out_buffer == NULL || buffer_size < BINARY_MAX_PACKET)
    {
        return 0;
    }
    
    size_t idx = 0;
    
    /* SYNC byte */
    out_buffer[idx++] = BINARY_SYNC_BYTE;
    
    /* Sequence number */
    out_buffer[idx++] = packet->seq;
    
    /* Length */
    out_buffer[idx++] = packet->length;
    
    /* Type */
    out_buffer[idx++] = (uint8_t)packet->type;
    
    /* Payload */
    if (packet->length > 0 && packet->payload != NULL)
    {
        memcpy(&out_buffer[idx], packet->payload, packet->length);
        idx += packet->length;
    }
    
    /* CRC16 over TYPE + PAYLOAD */
    uint16_t crc = binary_crc16(&out_buffer[1], idx - 1);
    out_buffer[idx++] = (crc >> 8) & 0xFF;
    out_buffer[idx++] = crc & 0xFF;
    
    return idx;
}

/**
 * Decode packet from bytes
 */
bool binary_decode(const uint8_t *data, size_t len, binary_packet_t *out_packet)
{
    if (data == NULL || len < BINARY_HEADER_SIZE || out_packet == NULL)
    {
        return false;
    }
    
    if (data[0] != BINARY_SYNC_BYTE)
    {
        return false;
    }
    
    uint8_t length = data[2];
    size_t expected = BINARY_HEADER_SIZE + length + BINARY_CRC_SIZE;
    
    if (len < expected)
    {
        return false;
    }
    
    /* Verify CRC */
    uint16_t received_crc = (data[expected - 2] << 8) | data[expected - 1];
    uint16_t computed_crc = binary_crc16(&data[1], expected - 3);
    
    if (received_crc != computed_crc)
    {
        return false;
    }
    
    out_packet->seq = data[1];
    out_packet->type = (packet_type_t)data[3];
    out_packet->length = length;
    
    if (length > 0)
    {
        memcpy(out_packet->payload, &data[4], length);
    }
    
    return true;
}

/**
 * Send ACK/NACK response
 */
void binary_send_ack(uint8_t acked_seq, uint8_t status)
{
    binary_packet_t packet;
    binary_ack_t ack;
    
    packet.seq = _next_seq++;
    packet.type = (status == 0) ? PKT_ACK : PKT_NACK;
    packet.length = sizeof(ack);
    
    ack.acked_seq = acked_seq;
    ack.status = status;
    
    memcpy(packet.payload, &ack, sizeof(ack));
    
    uint8_t buffer[BINARY_MAX_PACKET];
    size_t len = binary_encode(&packet, buffer, sizeof(buffer));
    
    if (len > 0)
    {
        usart_write(buffer, len);
    }
}

/**
 * Handle received command packet
 */
void binary_handle_command(const binary_command_t *cmd)
{
    if (cmd == NULL)
    {
        return;
    }
    
    printf("[BIN] CMD %d param=%u\n", cmd->cmd_id, (unsigned int)cmd->param);
    
    switch (cmd->cmd_id)
    {
        case CMD_ECHO:
            /* Echo back - could implement full echo response */
            binary_send_ack(0, 0);
            break;
            
        case CMD_REBOOT:
            printf("[BIN] Reboot command received\n");
            binary_send_ack(0, 0);
            /* Trigger reboot in main */
            break;
            
        case CMD_SET_MODE:
            {
                flight_mode_t new_mode = (flight_mode_t)cmd->param;
                printf("[BIN] Set mode: %d\n", new_mode);
                
                /* Update via system state */
                system_state_set_mode(new_mode);
                binary_send_ack(0, 0);
            }
            break;
            
        case CMD_PAYLOAD_CAPTURE:
            {
                bool enable = (cmd->param != 0);
                printf("[BIN] Payload capture: %s\n", enable ? "ON" : "OFF");
                /* Signal payload task */
                binary_send_ack(0, 0);
            }
            break;
            
        default:
            printf("[BIN] Unknown command: %d\n", cmd->cmd_id);
            binary_send_ack(0, 1);  /* NACK */
            break;
    }
}

/**
 * Initialize binary protocol parser
 */
void binary_protocol_init(void)
{
    memset(&_parser, 0, sizeof(_parser));
    _parser.state = STATE_SYNC;
    _next_seq = 0;
    
    printf("[BIN] Binary protocol initialized\n");
}

/**
 * Send telemetry in binary format
 */
void binary_send_telemetry(void)
{
    binary_packet_t packet;
    binary_telemetry_t tlm;
    dl_snapshot_t snap;
    
    /* Get current snapshot */
    data_layer_read(&snap);
    
    /* Build telemetry payload */
#ifdef PICO_BUILD
    tlm.timestamp_ms = 0;  /* Will be set by caller */
#else
    tlm.timestamp_ms = 0;
#endif
    
    tlm.attitude[0] = snap.state.attitude[0];
    tlm.attitude[1] = snap.state.attitude[1];
    tlm.attitude[2] = snap.state.attitude[2];
    tlm.rates[0] = snap.state.rates[0];
    tlm.rates[1] = snap.state.rates[1];
    tlm.rates[2] = snap.state.rates[2];
    tlm.temp = snap.state.temp;
    
    tlm.flags = 0;
    if (snap.state.imu_valid) tlm.flags |= 0x01;
    if (snap.state.temp_valid) tlm.flags |= 0x02;
    tlm.flags |= (snap.energy & 0x03) << 2;
    
    /* Build packet */
    packet.seq = _next_seq++;
    packet.type = PKT_TELEMETRY;
    packet.length = sizeof(tlm);
    memcpy(packet.payload, &tlm, sizeof(tlm));
    
    /* Encode and send */
    uint8_t buffer[BINARY_MAX_PACKET];
    size_t len = binary_encode(&packet, buffer, sizeof(buffer));
    
    if (len > 0)
    {
        usart_write(buffer, len);
    }
}

/**
 * Process incoming serial data
 */
void binary_protocol_process(const uint8_t *data, size_t len)
{
    binary_packet_t packet;
    
    for (size_t i = 0; i < len; i++)
    {
        if (binary_parse_byte(data[i], &packet))
        {
            /* Handle based on type */
            switch (packet.type)
            {
                case PKT_COMMAND:
                    if (packet.length >= 1)
                    {
                        binary_command_t *cmd = (binary_command_t *)packet.payload;
                        binary_handle_command(cmd);
                    }
                    break;
                    
                case PKT_ACK:
                    /* Handle ACK - could signal waiting command */
                    printf("[BIN] ACK received\n");
                    break;
                    
                case PKT_NACK:
                    printf("[BIN] NACK received\n");
                    break;
                    
                case PKT_HEARTBEAT:
                    /* Respond to heartbeat */
                    binary_send_ack(packet.seq, 0);
                    break;
                    
                default:
                    printf("[BIN] Unknown packet type: %d\n", packet.type);
                    break;
            }
        }
    }
}