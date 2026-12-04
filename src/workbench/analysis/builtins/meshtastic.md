# Meshtastic

Reads the shared LoRa scan. Detect requires sync word `0x2B`, a valid LoRa header and payload CRC, and a
readable Meshtastic header. Expect tries every LoRa frame with a valid LoRa header and reports
`sync: false` if none parse. Off disables this analyser.

The packet table gives capture time, node IDs, packet ID, hops, channel hash, port, key label and a summary.
The JSON keeps the parsed header and contents for each packet. Scalar values describe the first packet,
with counts for all packets in the key-up. `decrypt: public` tries known public keys and
`decrypt: off` leaves encrypted contents unread.
