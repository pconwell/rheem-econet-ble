# Home Assistant

The logger publishes each reading as one retained JSON message on the state topic (default `hvac/rheem`), and publishes [MQTT discovery](https://www.home-assistant.io/integrations/mqtt/#mqtt-discovery) configs so Home Assistant creates the device and its sensors automatically.

## Setup

1. **Broker:** install and start the **Mosquitto broker** add-on (Settings → Add-ons → Add-on store). If the MQTT integration already exists and its broker is `core-mosquitto`, this is done.
2. **Login:** create a Home Assistant user for the logger (Settings → People → Users; enable Advanced mode in your profile if the tab is hidden). Leave Administrator off. Mosquitto accepts Home Assistant users as MQTT logins. Don't reuse the `homeassistant` account the integration itself uses.
3. **Credentials on the logger host:** copy `systemd/rheem-ble-logger.env.example` to the path the service uses (`install.sh` does this), fill in `MQTT_USER` and `MQTT_PASSWORD`, and keep it `chmod 600`.
4. **Start the logger** with `--mqtt-host <home-assistant-ip>`. The journal shows `mqtt connected`.
5. The device appears under **Settings → Devices & services → MQTT**.

## Entities

Each reading becomes a sensor named after the device, e.g. *Rheem HVAC unit Airflow*. Numeric sensors have units and `state_class: measurement`, so Home Assistant keeps long-term statistics (hourly mean/min/max) for them indefinitely. Text sensors (mode, gas state, switches, calls) keep the recorder's normal history, 10 days by default.

Missing or disconnected values show as *unknown*.

Discovery configs are re-sent each time the logger connects to the broker. Use `--no-discovery` to define sensors yourself, and `--device-id` to keep entity IDs stable if you run more than one logger.

## Useful additions

**Longer history.** In `configuration.yaml`:

```yaml
recorder:
  purge_keep_days: 90
```

**Alert when the logger stops reporting.** This uses the Mode entity's `last_reported` time; adjust the entity ID to match yours:

```yaml
template:
  - binary_sensor:
      - name: "HVAC logger stale"
        device_class: problem
        state: >
          {{ (now() - states.sensor.rheem_hvac_unit_mode.last_reported).total_seconds() > 600 }}
```

**Alert on a safety switch.**

```yaml
automation:
  - alias: "HVAC safety switch opened"
    triggers:
      - trigger: state
        entity_id:
          - sensor.rheem_hvac_unit_rollout_switch
          - sensor.rheem_hvac_unit_main_limit_switch
        to: "Open"
    actions:
      - action: notify.notify
        data:
          message: "{{ trigger.to_state.name }} opened"
```
