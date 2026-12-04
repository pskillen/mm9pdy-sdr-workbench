# MeshCore

Reads the shared LoRa scan. Detect requires sync word `0x12`, a valid LoRa header and payload CRC, and
a readable MeshCore packet. Expect tries every LoRa frame with a valid LoRa header and reports
`sync: false` if none parse. Off disables this analyser.

The packet table gives capture time, route, payload type, hops, path, key label and a summary.
The JSON keeps parsed packets, including advert signature checks. Scalar values describe the first packet,
with counts for all packets in the key-up. `decrypt: public` tries the Public channel key and
`decrypt: off` leaves encrypted contents unread. Group text sender names are unverified.
