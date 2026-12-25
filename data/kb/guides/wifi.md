---
title: Corporate Wi-Fi Setup and Troubleshooting
category: guides
roles:
  - employee
  - contractor
  - manager
  - admin
---

# Corporate Wi-Fi Setup and Troubleshooting

## Connecting to Corporate Wi-Fi
1. Select the corporate SSID (`CorpNet-5G` or `CorpNet-WPA3`) from your device network settings.
2. Sign in with your corporate directory credentials (SSO/802.1X) and approve the MFA prompt if requested.
3. Confirm a valid internal IP address and DNS resolution before accessing internal tools.

## Common Fixes
- **Auth failure / expired cert:** Forget the network, reconnect, and re-enter your current directory password.
- **Captive portal or slow throughput:** Switch from 2.4 GHz to 5 GHz where available, toggle Wi-Fi off/on, and flush DNS (`ipconfig /flushdns` on Windows or `dscacheutil -flushcache` on macOS).
- **VPN conflict:** Disconnect split-tunnel VPN clients briefly if local LAN or printer discovery is blocked.

## When to Escalate
Open a helpdesk ticket with your building/floor, MAC address, approximate failure timestamp, and whether wired Ethernet works.
