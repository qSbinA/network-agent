# UniFi cloud (Site Manager)

**Device:** none on your network. It asks the UniFi cloud (`api.ui.com`) about the consoles of your ui.com account, so it also works away from home.

**Settings:** one read-only API key from unifi.ui.com > Settings > API Keys. It is sent to `api.ui.com` and nowhere else; no setting can change that address.

**Tools:**

- `cloud_status`, `cloud_list`, `cloud_isp`: consoles, sites, devices, and latency, loss and outages of the internet line.
- `cloud_read`: any other address below `v1/` and `ea/`, also an app of a console through the cloud.
- `find_option`, `refresh_map`: where something is. The web page of unifi.ui.com can't be read with a key, so its menu entries are given as `unknown` until the agent has seen them. The map stays in `local/maps/`.

**Changes:** none. It only reads.

**Good to know:** names and mail addresses of people are left out of answers. A key that the cloud refuses is not tried again. At home the local recipes know more.
