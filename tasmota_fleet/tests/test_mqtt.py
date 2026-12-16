import json

from tasmota_fleet.mqtt import MqttBridge

from test_fleet import env  # noqa: F401  (fixture)


async def test_discovery_and_telemetry(env):
    f, *_ = env
    b = MqttBridge(f, {"host": "x"})
    cfg = {"ip": "172.16.5.42", "dn": "Temp-Carport", "hn": "carport", "mac": "A1B2C3D4E5F6",
           "md": "Generic", "sw": "15.5.0.2", "t": "tasmota_D4E5F6", "ft": "%prefix%/%topic%/"}
    await b._handle("tasmota/discovery/A1B2C3D4E5F6/config", json.dumps(cfg).encode())
    dev = f.store.devices["a1b2c3d4e5f6"]
    assert dev["name"] == "Temp-Carport" and dev["fw"] == "15.5.0.2" and dev["source"] == "mqtt"
    await b._handle("tele/tasmota_D4E5F6/SENSOR", b'{"Time":"x","DS18B20":{"Temperature":3.5}}')
    assert dev["sensors"] == {"DS18B20.Temperature": 3.5}
    await b._handle("tele/tasmota_D4E5F6/STATE", b'{"POWER":"ON","Wifi":{"RSSI":44}}')
    assert dev["power"] == {"POWER": "ON"} and dev["rssi"] == 44
    await b._handle("tele/tasmota_D4E5F6/LWT", b"Offline")
    assert dev["online"] is False
    await b._handle("tele/unknown/SENSOR", b"garbage")  # ignored, no exception
