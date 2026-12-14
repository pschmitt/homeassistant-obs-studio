# Connection setup

OBS Studio 28 or later includes a WebSocket v5 server. Enable it under
**Tools → WebSocket Server Settings**, configure authentication, and add
**OBS Studio** under Home Assistant's **Settings → Devices & services → Add
integration**. The OBS WebSocket port defaults to 4455. Home Assistant
installs its `obsws-python` dependency automatically.

For a server reachable from Home Assistant over the network, use its host,
port and WebSocket password in the integration's config flow. The integration
also supports an SSH tunnel if OBS listens only on localhost. Enable the
SSH tunnel option and pick an
[SSH Host](https://github.com/pschmitt/homeassistant-ssh-host) device, which
holds the SSH server, user, key and pinned host key. The OBS host is then the
address of OBS as seen from that server, usually `localhost`.

Without SSH Host, open **Manual SSH settings** and enter the SSH host, user and
a pre-authorized key path (the default is `/config/.ssh/id_ed25519`). The key's
public half must be in the remote account's `~/.ssh/authorized_keys`; paste the
server's known_hosts line to verify its host key. Do not expose OBS WebSocket without authentication.
