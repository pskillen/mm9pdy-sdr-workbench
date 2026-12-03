# MeshCore

**Status:** In progress: tested on synthetic signals and two stored MeshCore captures; a live check is pending.

The MeshCore analyser reads the shared LoRa scan. Detect requires MeshCore sync word `0x12`, a valid
LoRa header and payload CRC, and a readable MeshCore packet. Expect tries every frame with a valid
LoRa header. Off disables the analyser. [Project settings](../../reference/project-format.md#meshtastic-and-meshcore-options)

Packet headers carry the route, payload type and path, including for encrypted packets. Adverts carry
a node name, type, optional position and a signature the analyser checks. The Public channel key opens
supported group messages. Group text sender names are unverified. Encrypted direct messages, private
channels and hashtag channels stay unreadable. Set `decrypt` to `off` to leave Public channel contents
encrypted in the readings too.

The Inspector lists one row per packet. The first packet provides the scalar readings for project
tests and CSV. The revision JSON and JSON export carry the parsed packets. Results and exports can
contain other people's public-channel texts and positions. [Export format](../../reference/export.md#mesh-packets)

The automated tests also replay stored MeshCore IQ. They check that a Public packet opens and a hashtag
channel packet keeps its encrypted contents. The real-radio check uses a live receiver and remains pending.
