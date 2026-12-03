# Meshtastic

**Status:** In progress: tested on synthetic signals only; a real-radio check is pending.

The Meshtastic analyser reads the shared LoRa scan at the capture's sample rate. Detect requires the
Meshtastic sync word `0x2B`, a valid LoRa header and payload CRC, and a readable Meshtastic header.
Expect tries every frame with a valid LoRa header. Off disables the analyser. The LoRa card can be
disabled independently. [Project settings](../../reference/project-format.md#meshtastic-and-meshcore-options)

Each readable Meshtastic header provides the source and destination IDs, packet ID, hop limits and
channel hash, including on encrypted packets. Where contents are readable, the analyser identifies
the application port and reads text, positions, node information and supported telemetry. The default
public key can open public-channel content. Encrypted direct messages and private channels stay
unreadable. Set `decrypt` to `off` to leave encrypted public-channel contents unread.

The Inspector lists one row per packet. The first packet provides the scalar readings for project
tests and CSV. The revision JSON and JSON export carry the parsed packets. Results and exports can
contain other people's public-channel texts and positions. [Export format](../../reference/export.md#mesh-packets)
