"""MQTT to Home Assistant, with discovery. Availability uses a last-will, so HA shows the
entities unavailable if the watcher dies."""
import json
import logging

log = logging.getLogger(__name__)

DEVICE = {"identifiers": ["birdbox"], "name": "Bird box", "manufacturer": "Green Feathers",
          "model": "GFIP3 (watcher)"}


class Mqtt:
    def __init__(self, host, port, prefix):
        self.prefix, self.client = prefix, None
        if not host:
            return
        import paho.mqtt.client as mqtt
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"{prefix}-watcher")
        c.will_set(f"{prefix}/status", "offline", retain=True)
        c.connect(host, port, keepalive=60)
        c.loop_start()
        self.client = c
        self._discovery()
        self.pub("status", "online")

    def pub(self, topic, payload, retain=True):
        if self.client:
            self.client.publish(f"{self.prefix}/{topic}", payload, retain=retain)

    def _discovery(self):
        avail = {"availability_topic": f"{self.prefix}/status", "device": DEVICE}
        entities = [
            ("binary_sensor", "activity", {"name": "Activity", "device_class": "motion",
                                           "state_topic": f"{self.prefix}/activity"}),
            ("sensor", "visits_today", {"name": "Visits today", "state_class": "measurement",
                                        "icon": "mdi:bird", "state_topic": f"{self.prefix}/visits_today"}),
            ("sensor", "last_visit", {"name": "Last visit", "device_class": "timestamp",
                                      "state_topic": f"{self.prefix}/last_visit"}),
        ]
        for comp, obj, cfg in entities:
            cfg.update(avail, unique_id=f"birdbox_{obj}", object_id=f"birdbox_{obj}")
            self.client.publish(f"homeassistant/{comp}/birdbox/{obj}/config", json.dumps(cfg), retain=True)
