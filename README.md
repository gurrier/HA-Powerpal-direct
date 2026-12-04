_This repository is not affiliated with Powerpal._

# Powerpal Direct for Home Assistant

Connects Home Assistant straight to a Powerpal energy monitor over Bluetooth. No ESP32
gateway and no cloud. Use a Bluetooth adapter on the Home Assistant host, or any
[ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) in range of
the meter box.

This replaces [esphome-powerpal_ble](https://github.com/gurrier/esphome-powerpal_ble). It
also does something the ESP32 gateway couldn't: after any outage it reads back the
readings the Powerpal stored in the meantime, so the energy total has no gaps. That uses
the history protocol worked out in
[Powerpal-protocol](https://github.com/gurrier/Powerpal-protocol).

## What you need

- A Powerpal that's already been set up with the Powerpal app.
- Its **6-digit pairing code**. It's on the card that came with the Powerpal, and in the
  Powerpal app.
- Your meter's pulse rate, printed on the meter as **imp/kWh** (usually 1000).
- Bluetooth in range of the Powerpal: the Home Assistant host's own adapter, or an ESPHome
  Bluetooth proxy with `active: true`. Both can bond (see [Bonding](#bonding)).

**Turn off the ESP32 gateway first**, and in the Powerpal app turn on **Remote Connection**
(Settings → Manage), which stops the phone connecting to the Powerpal itself and shows the
cloud's data instead. The Powerpal accepts one
connection at a time and stops advertising while anything holds it, so Home Assistant
won't even see it until it's free.

> **Tip:** your old gateway ESP32 is already in the right spot. Reflash it as an ESPHome
> Bluetooth proxy (`bluetooth_proxy: active: true`) and this integration can connect
> through it.

## Installation

### Marketplace (HACS)

Powerpal Direct is in the community store: in Home Assistant 2026.11 or later open
**Settings → Marketplace**, in earlier versions open **HACS**, search for **Powerpal
Direct**, download it, and restart Home Assistant. (If the store hasn't picked it up yet,
⋮ → **Custom repositories** → add this repository's URL as an **Integration** does the same.)

### Manual

Copy `custom_components/powerpal_direct` into your Home Assistant `config/custom_components/`
folder and restart.

## Setup

The Powerpal should be discovered automatically: look for it under **Settings → Devices &
services**. If it isn't, use **Add integration → Powerpal Direct** to pick it from the
Bluetooth devices in range. If it isn't listed there either, something else is still
connected to it.

Enter the pairing code and pulse rate. Home Assistant bonds with the Powerpal, checks the
code, and creates the device. Counting starts from that moment; history from before setup
isn't imported.

## Bonding

The Powerpal answers nothing until the host it's talking to has bonded with it over
Bluetooth. That bond is separate from the pairing code: the code is checked afterwards, at
the application level. Bonding is what earlier attempts at a direct integration missed.
Without it, every read fails, which looks like a wrong pairing code.

The ceremony is "Just Works", so there's nothing to type. But the Powerpal only accepts a
bond requested *with* man-in-the-middle protection, even though Just Works can't provide
it. On Windows the plain "Encryption" level is refused and only "EncryptionAndAuthentication"
works. Hosts differ in what they ask for:

- **Local adapter (BlueZ):** with no pairing agent registered, BlueZ asks for a bond
  without MITM protection, and the Powerpal fails the pairing with `AuthenticationFailed`.
  That's why earlier direct integrations never got past bonding. While it connects, this
  integration registers a pairing agent with a display-and-keyboard capability, which makes
  BlueZ ask for MITM protection. The pairing is still Just Works, and the agent only
  answers for the Powerpal being connected. Verified on a real Powerpal (firmware
  `1.0.4_3`) through a Home Assistant OS host's Intel adapter: without the agent it failed
  every time, with it it bonded first time.
- **ESPHome Bluetooth proxy:** pairs using the ESP32's own Bluetooth stack and settings,
  the same ones the ESP32 gateway bonded with. Not yet verified through this integration.

Two things the Powerpal needs after bonding, both done automatically, as the ESP32 gateway
did:

- **The pairing code is written with a write request.** The characteristic doesn't accept
  write commands, and on BlueZ a write command is silently ignored.
- **The clock is set.** On first bonding with Home Assistant, the Powerpal was seen to clear
  its clock, its stored history and its reading interval. It then sent no readings until
  its clock was set. The integration sets the clock whenever that's needed: see
  [Keeping the Powerpal's clock right](#keeping-the-powerpals-clock-right).

### Choosing a proxy

Only a proxy that can make connections can reach the Powerpal: an ESP32 running ESPHome
with `bluetooth_proxy: active: true`. ESP32-based smart plugs flashed with ESPHome work well
for this. Passive proxies are fine to keep alongside, but they can only hear the Powerpal,
never connect to it. Home Assistant picks a connectable proxy automatically.

- **Signal:** put the active proxy as close to the meter box as you can. As a guide from
  the ESP32 gateway, aim for better than about -75 dBm; around -85 dBm drops are frequent.
- **Connection slots:** an ESP32 proxy has a few connection slots (3 by default). When
  staying connected, this integration holds one permanently. If other devices need them,
  set a **Catch-up interval** so the slot is only used briefly.

If bonding fails, the integration doesn't keep retrying. It raises a Repairs issue and
tries again every 30 minutes, or when you press **Reconnect**.

## Entities

Named after the ESP32 gateway's entities, so they're familiar if you're moving from
[esphome-powerpal_ble](https://github.com/gurrier/esphome-powerpal_ble).

| Entity | Description |
|---|---|
| Power | Average power over the latest one-minute reading, in W. Its `measured_over` attribute says what the figure covers; see [Refresh](#refreshing-power-on-demand) |
| Total Energy | Lifetime total in kWh, kept across restarts. For the Energy dashboard, the hourly statistic is better: see [Energy dashboard](#energy-dashboard) |
| Daily Energy | Total since local midnight, in kWh |
| Half-Hour Energy | Energy so far in the current clock half hour, in kWh, booked by each reading's own time. For demand tariffs; see [Half-hour energy](#half-hour-energy-for-demand-tariffs) |
| Timestamp | Time of the newest reading counted, from the Powerpal's own clock |
| Pulses | Meter pulses counted in the latest one-minute reading |
| Watt Hours | Energy in the latest reading, in whole Wh |
| Cost | That energy at your **Cost per kWh** option (0 unless set) |
| Battery | Powerpal battery level |
| LED Sensitivity | The Powerpal's LED sensor sensitivity (1-14, default 9) |
| Device ID | The Powerpal's serial number, which is also its ID in Powerpal's cloud |
| Cloud Upload | Sends your readings to Powerpal's cloud, as the phone app would. **Off by default**; see [Powerpal's cloud](#powerpals-cloud) |
| Last Cloud Upload | When readings last reached Powerpal's cloud |
| BLE Connection | Turn off to release the Powerpal (e.g. so the phone app or an ESP32 gateway can connect). Stays as set across restarts |
| Advertisement RSSI | The Powerpal's signal strength while it's free. Unknown while connected, since a connected Powerpal stops advertising |
| Advertisement Rate | Advertisements heard per minute. Non-zero means the connection was down during that minute |
| Last Stall | What happened the last time the connection was lost, how long the gap was, and how much was recovered from the Powerpal's history. Kept across restarts |
| Connectivity | Whether Home Assistant currently holds the Powerpal's connection |
| Clock Offset | How far the Powerpal's clock is behind Home Assistant's (negative: ahead), in seconds, worked out from when readings arrive. A second or two is normal delivery time |
| Connected Via | The Bluetooth adapter or proxy holding the connection, e.g. `hci0 (18:1D:EA:F5:66:6B)`. Its history shows whenever the connection moves between them. Each one bonds with the Powerpal separately, so frequent moves are worth avoiding |
| Refresh | Measures power right now from the Powerpal's pulse timing, instead of waiting for the next one-minute reading; see [Refresh](#refreshing-power-on-demand) |
| Reconnect | Drops the connection and reconnects straight away |

Disabled by default: **Oldest Stored Reading** (how far back the Powerpal's history goes)
and **Set Clock** (sets the Powerpal's clock now; it's normally kept right automatically).

### Refreshing power on demand

A reading covers the minute before it arrives, so after switching a big load on or off,
Power takes up to a minute to show it. **Refresh** asks the Powerpal for the time between
its last two meter pulses, which gives the power at that moment, and Power shows that
figure until the next reading replaces it. It takes a second or two. If no pulse has come
for longer than that interval, the load has dropped, and Power shows the most it can now
be, worked out from the time since the last pulse. The same happens on connecting, so
Power is there seconds after a restart instead of a minute later.

Power's `measured_over` attribute tells the two apart: `1 min` for a reading, or something
like `0.47 s between the last two pulses` or `12.0 s since the last pulse, so at most this`
after a Refresh. Pressing Refresh within 5 seconds of the last one keeps that reading.

Automations can press it, which is the point. An automation that triggers when the car
charger, hot water or air conditioner changes state and presses Refresh has the new
household figure within seconds, instead of a minute later: useful under a demand tariff,
where the cost is set by the highest half-hour average. The generic
`homeassistant.update_entity` action on the Power sensor does the same as the button.
A Refresh is two short reads over the connection already held, so it costs the Powerpal's
battery less than one of its ordinary readings does.

### Half-hour energy for demand tariffs

A demand tariff bills the highest half-hour average in the month, so what matters is the
energy in each clock half hour as the meter sees it. A utility meter on Total Energy can't
quite give that: it files energy by when it arrives, and the reading for the 29th minute
arrives 13 seconds after the half hour ends, so it lands in the next one. After an outage,
everything recovered lands in whichever half hour catch-up happens in.

**Half-Hour Energy** books each reading to the half hour its own timestamp falls in, the
same way Daily Energy books by day, so both of those are right. It resets on the clock at
:00 and :30 (its `last_reset`), and its attributes carry what an automation needs:

| Attribute | Meaning |
|---|---|
| `period_start`, `period_end` | The half hour being counted |
| `records_to` | Where counted energy ends. The minute in progress isn't in any reading yet; multiply Power by the time since this to estimate it |
| `last_period`, `last_period_kw` | The finished half hour before this one, in kWh and as its average demand in kW |
| `last_period_start` | Which half hour that was |

`last_period` is final about 15 seconds after the boundary, once the boundary minute's
reading has arrived, so an automation that records the peak should run at 20 to 30 seconds
past rather than on the boundary. A catch-up that brings minutes from the previous half
hour adds them to `last_period`; anything older goes only to the totals.

To project where the current half hour will end, add Power times the time left, including
the gap since `records_to`:

```yaml
{% set so_far = states('sensor.powerpal_half_hour_energy') | float(0) %}
{% set kw = states('sensor.powerpal_power') | float(0) / 1000 %}
{% set left_h = (as_datetime(state_attr('sensor.powerpal_half_hour_energy', 'period_end')) - now()).total_seconds() / 3600 %}
{% set gap_h = (now() - as_datetime(state_attr('sensor.powerpal_half_hour_energy', 'records_to'))).total_seconds() / 3600 %}
{{ (so_far + kw * (gap_h + left_h)) | round(3) }}
```

Press **Refresh** when a big load switches and `kw` is right within seconds.

The gateway entities with no counterpart here are the ones about the ESP32 itself (Restart,
ESPHome Version, Heap Free, WiFi Signal, Reset Reason, firmware update, the component
version, and the watchdog's restart count and reason), plus API Key and the button that
retrieved it. The API key is never exposed as an entity: Powerpal Direct reads it from the
Powerpal whenever it needs it. Link RSSI isn't available yet.

## Powerpal's cloud

While Home Assistant holds the Powerpal's connection, the Powerpal app can't connect, so
the app and Powerpal's cloud stop getting your readings. Turn on **Cloud Upload** to send
them from Home Assistant instead:

- Readings go up once every half hour: a minute after each half hour ends, every reading
  from the half hours completed so far goes in one request with its own timestamp,
  including readings recovered from the Powerpal's history after an outage. **Last Cloud
  Upload** moves twice an hour, and the cloud runs about half an hour behind.
- It uses the API key and device ID read from the Powerpal itself, so there's nothing to
  copy or keep in `secrets.yaml`.
- If Powerpal's cloud can't be reached, readings wait (across restarts too, up to a week's
  worth) and go up once it's back.
- Why half-hourly: since 7 November 2026, Powerpal's cloud keeps only the first upload it
  stores in each half-hour window and discards any reading older than the newest it
  already holds, while answering every upload with success. Sending a reading a minute,
  as versions up to 1.0.2 did, left it with two readings an hour, and what a window's
  upload doesn't carry can't be sent later. One complete batch per window is the only way
  it keeps everything.
- Gaps in Powerpal's cloud are permanent. Every attempt to fill a period behind the
  cloud's newest record has been discarded, from this integration and from the Powerpal
  app alike: the app syncs days of history from the Powerpal into the phone's own copy,
  which is what it then shows you, but the cloud kept only the current half hour of it.
  The line is the newest timestamp the cloud has *seen*, not the newest it stored, so
  two uploaders taking turns on one Powerpal leave holes neither can fill. Keep one
  uploader, let it send every reading in order, and leave the phone app on Remote
  Connection while Home Assistant holds the device.
- It stays as you set it across restarts. Turning it off stops sending immediately, and
  drops anything still waiting.

It's off by default because it shares your usage with Powerpal.

If you already upload readings with your own automation and `rest_command` (common with the
ESP32 gateway), disable that automation before turning this on, or readings will be sent
twice. See [Migrating from the ESP32 gateway](#migrating-from-the-esp32-gateway).

## Migrating from the ESP32 gateway

Powerpal Direct can take over the gateway's entities, so history, long-term statistics,
the Energy dashboard, utility meters and automations all carry on without editing anything.

1. **Turn off any automation that uploads readings to Powerpal's cloud** with a
   `rest_command` (Settings → Automations & scenes → the automation → ⋮ → **Disable**).
   Powerpal Direct takes over the gateway's Pulses, Watt Hours and Cost entities, so such an
   automation would carry on firing on the new sensors and send every reading twice if you
   turn on **Cloud Upload**. Once Cloud Upload is working, the automation, its
   `rest_command` and any API key kept in `secrets.yaml` for it can be deleted. Powerpal
   Direct reads the key from the Powerpal.
2. **Add Powerpal Direct** (Settings → Devices & services → Add integration). While the
   gateway is running, the Powerpal can't be discovered, because the gateway holds its only
   connection; setup notices the gateway and asks whether to **take over**. Say yes and it
   does the rest: it switches the gateway's own BLE connection off so the Powerpal is free,
   waits for it, pairs with it, and disables the gateway's ESPHome entry so its entity
   records can be adopted. The same question is asked if you had already disabled or
   deleted the gateway's entry yourself; nothing of the gateway's is touched unless you say
   yes, and your answer is kept with the entry. Setup also works out the gateway's pulses
   per kWh from its recorded Pulses and Watt Hours and fills it in for you to confirm. It
   must match the gateway's, or the total carried over is rescaled. Cost per kWh is carried
   over the same way.
3. **Power the ESP32 off** (or reflash it as a Bluetooth proxy). Its connection switch comes
   back on if it restarts, and it would then take the Powerpal back.
4. **Everything carries on.** Powerpal Direct adopts the gateway's entity records whole:
   the same entity IDs, names, areas, customisations and registry records, so history, the
   Energy dashboard (cost sensor included), utility meters and automations need no changes.
   Total Energy starts from the gateway's last Total Energy rather than zero, today's Daily
   Energy carries on, and the gateway's last Timestamp becomes the starting point, so the
   first catch-up fetches the minutes since the gateway stopped from the Powerpal's own
   history.
5. **Delete the gateway's ESPHome entry** whenever you like. Its remaining entities (the
   ESP32's own: WiFi signal, heap, reset reason, watchdog) go with it; the adopted ones stay.

Things to know:

- **If you deleted the gateway's entry instead of disabling it**, Powerpal Direct still
  takes over its entity IDs (Home Assistant remembers removed entities for 30 days), but
  under new registry records. History carries on, with one catch: Home Assistant keys the
  Energy dashboard's cost sensor to the registry record, so the first restart afterwards
  creates a new cost sensor, `…total_energy_cost_2`, starting from zero, and leaves the old
  one (with all the cost history) orphaned. To keep the history: under Settings → Devices &
  services → Entities, delete the old `…total_energy_cost` (shown as unavailable), then
  rename `…total_energy_cost_2` to that ID.
- Only entities that don't exist yet are taken over this way. If Powerpal Direct was already
  set up alongside the gateway (or you answered no to the take-over), delete Powerpal
  Direct, then add it again and answer yes. The Bluetooth bond is kept, so it only needs the
  pairing code again.
- The gateway's entities are recognised by the names the ESPHome component documents. If
  you renamed them in your YAML, rename Powerpal Direct's entities by hand instead
  (Settings → Entities → the entity → entity ID). Home Assistant then attaches the old
  history to the new entity.
- The adopted entities keep the gateway's entity IDs for good; Powerpal Direct never
  renames them, because your automations and dashboards point at them. If you'd rather have
  the IDs a fresh install would give, rename them yourself (Settings → Entities → the entity
  → entity ID): Home Assistant carries the history and statistics across and offers to
  update references in automations, scripts and dashboards.
- Pulses and Watt Hours now have units, so from the switch-over on they're graphed as
  numbers. Their earlier history is kept.
- Automations watching the gateway's Timestamp (e.g. a "readings stalled" alert) carry on
  working, since Powerpal Direct now owns that entity. Ones watching the ESP32's own
  entities, such as its reset reason, can never fire again and can be deleted.

## Options

| Option | Default | Description |
|---|---|---|
| Meter pulses per kWh | 1000 | Changing it rescales the whole total, not just new readings |
| Catch-up interval | 0 | `0` stays connected for live readings, as the ESP32 gateway did. Any other value connects every that many minutes, fetches the readings stored since the last visit, and disconnects. Power then only updates at each visit, but the Bluetooth connection slot is free in between |
| Live reading interval | 1 | When staying connected: minutes between the Powerpal's live readings |
| Cost per kWh | 0 | Flat rate for the **Cost** sensor |

## How it works

1. **Bond.** Standard BLE bonding, "Just Works", so there's nothing to enter. The Powerpal
   refuses every read until it's bonded.
2. **Authenticate.** The pairing code is written to `59DA0011` as a little-endian uint32.
   This is an application-level check, separate from the bond. Reading the API key from
   `59DA0009` confirms it worked.
3. **Catch up.** `59DA0005` gives the oldest and newest stored readings. Everything newer
   than the last reading already counted is requested by writing a `[start][end]` window to
   `59DA0002`. The Powerpal replays it as notifications on `59DA0001`, one per minute of
   history.
4. **Stream** (when staying connected). Live readings keep arriving on `59DA0001`. If one
   shows minutes went missing while the link stayed up, those are fetched from history
   before it's counted. If readings stop altogether, the integration reconnects.
5. **Refresh** (on request). `59DA0003` holds the milliseconds between the last two meter
   pulses and `59DA0012` the milliseconds since the last one; both are plain reads. One
   pulse is 1/*pulses per kWh* kWh, so the longer of the two spans gives the power now
   (or, if the elapsed time is the longer, its upper bound). `59DA0003` notifies on each
   pulse too, but the link's connection interval throttles those to one every second or
   two at high load, so reading is both simpler and no less current.

The last reading counted is saved with the totals, and every reading carries its own
timestamp, so replaying history never counts a minute twice. Readings are booked to the day
they were measured on, so history replayed after midnight lands in yesterday, not today.

### Keeping the Powerpal's clock right

The Powerpal stamps every reading from its own clock and sends nothing at all while that
clock is unset, as it is after a reset. The integration sets it only when there's a reason:

- on connecting, when the Powerpal's stored history is empty, as after a reset;
- when a connection has been up for two and a half minutes and no reading has come;
- when the clock has drifted more than 20 seconds from Home Assistant's, judged by when
  live readings arrive (the Clock Offset sensor), and not more often than every 6 hours.

The Powerpal's clock gains about 3 seconds a day while connected, so expect a correction
every week or so. The limit is deliberately tight: the Powerpal re-stamps its stored
readings by about the same offset when they're replayed, and a copy stamped half a minute
or more after the live reading it duplicates would be counted as a new minute. A correction
moves the last-counted mark by the same amount, so nothing is lost or double counted. The
**Set Clock** button does the same by hand.

### Things to know

- **Total Energy's own statistics put recovered energy in the hour it was recovered.**
  Home Assistant compiles a sensor's statistics from when its state changes, so after an
  outage they show the recovered energy in the hour catch-up happened. The total is right.
  For the hour-by-hour split, use the hourly statistic: see [Energy dashboard](#energy-dashboard).
- **An outage longer than the Powerpal's stored history loses the oldest minutes.** The
  log says how many. How much the Powerpal keeps isn't known yet; it's been seen holding
  over 12 hours.
- **Bonding a new host may reset the Powerpal.** When Home Assistant first bonded, the
  Powerpal's stored history was empty and its clock unset. Expect to lose any readings it
  held from before. If your phone app has trouble afterwards, pair the phone again.
- Nothing ever writes to the Nordic DFU service (`0xFE59`), which is the firmware update
  path.

## Troubleshooting

Turn on debug logging for `custom_components.powerpal_direct` (and
`bleak_retry_connector` for connection problems), and download diagnostics from the
device page. Diagnostics include the last catch-up and the saved counters, with the
pairing code and API key redacted.

- **"… is connected but sends no readings" Repairs issue**: the Powerpal accepts a wrong
  pairing code without complaint and simply never sends readings, so this is how a wrong
  code shows up. Check the 6-digit code and enter it again under Settings → Devices &
  services → Powerpal Direct → ⋮ → **Reconfigure**. The issue clears itself once readings
  arrive. (Setup can't verify the code for the same reason.)
- **Reauthentication requested**: the same thing, raised when the Powerpal rejected a
  read outright. Check the code.
- **"Can't bond over Bluetooth" Repairs issue**: see [Bonding](#bonding). Use an ESPHome
  Bluetooth proxy, and on a local adapter remove the stale record with
  `bluetoothctl remove <address>`.
- **Proxy says pairing isn't available**: update the proxy's ESPHome firmware.
- **"Only heard by … which can't make connections" in the log**: the scanner that hears the
  Powerpal is passive-only. Add `active: true` to the proxy, or move a connectable adapter
  or proxy within range.
- **Frequent disconnects**: the signal is too weak. Move the adapter or proxy closer, or
  add a proxy near the meter box.

## Development

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

The tests run against a simulated Powerpal (`tests/fakes.py`) that replays history the
way the real one does, including live readings crossing a history reply.

## Credits

Builds on the protocol work of WeekendWarrior1 and muneeb1990, the
[esphome-powerpal_ble](https://github.com/gurrier/esphome-powerpal_ble) component, and the
history protocol documented in [Powerpal-protocol](https://github.com/gurrier/Powerpal-protocol).

## Licence

GPL-3.0-only. Copyright 2026 [gurrier](https://github.com/gurrier). The full text is in
[LICENSE](LICENSE).
