"""Room-control tests against a fake device, without sockets."""

import base64
import json
import unittest

from custom_components.tuya_vacuum_local_map import connection as conn
from custom_components.tuya_vacuum_local_map import room_control as mod

MAP = {
    "data": {
        "mapId": 1234,
        "autoAreaValue": [{"id": i, "name": str(i)} for i in range(1, 7)],
    },
    "infoType": 21004,
}
COMMAND = {
    "dInfo": {"ts": "1600000000000", "userId": "synthetic"},
    "data": {
        "cmds": [
            {
                "data": {
                    "cleanId": [-3],
                    "extraAreas": [],
                    "mapId": 1234,
                    "segmentId": [1],
                },
                "infoType": 21023,
            },
            {"data": {"mode": "reAppointClean"}, "infoType": 21005},
        ],
        "mainCmds": [21005],
    },
    "infoType": 30000,
    "message": "ok",
}
IDLE = {"101": False, "105": "charged"}


def encoded(frame):
    return base64.b64encode(json.dumps(frame).encode()).decode()


def feed(channel, frame):
    channel.observe({"127": encoded(frame)})


class Fake:
    def __init__(self):
        self.socket = object()
        self.status_reply = {"dps": dict(IDLE)}
        self.sent = []
        self.sendRetryLimit = None

    def status(self):
        return self.status_reply

    def set_sendRetryLimit(self, value):
        self.sendRetryLimit = value

    def set_value(self, dp, data):
        assert self.sendRetryLimit == 0
        self.sent.append((dp, data))
        return {"dps": {}}


class Tests(unittest.TestCase):
    def setUp(self):
        self.time = 100.0
        self.channel = mod.RoomControl(True, clock=lambda: self.time)
        self.channel.reset(True)
        feed(self.channel, MAP)
        feed(self.channel, COMMAND)

    def test_six_rooms_single(self):
        for room in range(1, 7):
            self.time += 61
            result = json.loads(base64.b64decode(self.channel.payload([room], IDLE)))
            self.assertEqual(result["data"]["cmds"][0]["data"]["segmentId"], [room])
            self.assertEqual(result["data"]["cmds"][0]["data"]["mapId"], 1234)
            self.assertEqual(result["data"]["cmds"][1], COMMAND["data"]["cmds"][1])

    def test_multi(self):
        data = json.loads(base64.b64decode(self.channel.payload([2, 4, 6], IDLE)))
        self.assertEqual(data["data"]["cmds"][0]["data"]["segmentId"], [2, 4, 6])

    def test_room_name_resolution(self):
        names = {
            1: "Study",
            2: "Galley",
            3: "Lounge",
            4: "Guest room",
            5: "Utility",
            6: "Entry",
        }
        self.assertEqual(mod.resolve_rooms(names, [" galley ", "GUEST ROOM"]), [2, 4])
        for name in ["Gal", "", "Galley Annex"]:
            with self.assertRaises(mod.RoomControlError):
                mod.resolve_rooms(names, [name])
        with self.assertRaises(mod.RoomControlError):
            mod.resolve_rooms({1: "Entry", 2: "entry"}, ["Entry"])

    def test_bad_ids(self):
        for rooms in [[], [99], [True], [1, 1], ["1"], [-1]]:
            with self.subTest(rooms=rooms), self.assertRaises(mod.RoomControlError):
                self.channel.request(rooms)

    def test_no_template(self):
        self.channel.reset(True)
        feed(self.channel, MAP)
        with self.assertRaises(mod.RoomControlError):
            self.channel.request([1])

    def test_wrong_dp(self):
        self.channel.reset(True)
        feed(self.channel, MAP)
        self.channel.observe({"129": encoded(COMMAND)})
        with self.assertRaises(mod.RoomControlError):
            self.channel.request([1])

    def test_bad_frame(self):
        self.channel.reset(True)
        feed(self.channel, MAP)
        for frame in [
            dict(COMMAND, infoType=129),
            dict(COMMAND, data={"cmds": [], "mainCmds": [21005]}),
            dict(COMMAND, unexpected="x"),
        ]:
            feed(self.channel, frame)
        with self.assertRaises(mod.RoomControlError):
            self.channel.request([1])

    def test_map_change(self):
        feed(
            self.channel,
            {
                "infoType": 21004,
                "data": {"mapId": 1235, "autoAreaValue": [{"id": 1}]},
            },
        )
        with self.assertRaises(mod.RoomControlError):
            self.channel.request([1])

    def test_stale(self):
        self.time += 3601
        with self.assertRaises(mod.RoomControlError):
            self.channel.request([1])

    def test_non_idle_or_unknown(self):
        for status in [
            {"101": True, "105": "charged"},
            {"101": False, "105": "selectroom"},
            {"105": "charged"},
            {},
            None,
        ]:
            with self.subTest(status=status), self.assertRaises(mod.RoomControlError):
                self.channel.payload([1], status)

    def test_disabled(self):
        disabled = mod.RoomControl()
        disabled.reset(True)
        feed(disabled, MAP)
        feed(disabled, COMMAND)
        with self.assertRaises(mod.RoomControlError):
            disabled.request([1])

    def test_cancel_before_send(self):
        future = self.channel.request([1])
        self.assertTrue(future.cancel())
        self.assertIsNone(self.channel.take())

    def test_disconnect_pending(self):
        future = self.channel.request([1])
        self.channel.reset()
        with self.assertRaises(mod.RoomControlError):
            future.result()

    def test_cooldown(self):
        self.channel.payload([1], IDLE)
        with self.assertRaises(mod.RoomControlError):
            self.channel.request([2])

    def worker(self):
        worker = conn.DeviceConnection(
            "fake",
            "fake",
            "fake",
            3.3,
            lambda _: None,
            enable_room_control=True,
            clock=lambda: self.time,
        )
        worker.room_control = self.channel
        fake = Fake()
        device = conn.RoomCommandDevice(fake)
        device.socket_replaced()
        return worker, fake, device

    def test_real_transport_entry(self):
        worker, fake, device = self.worker()
        future = self.channel.request([2])
        worker._process_room_command(device)
        self.assertIsNone(future.result())
        self.assertEqual(len(fake.sent), 1)
        self.assertEqual(fake.sent[0][0], "127")
        self.assertIsNone(fake.sendRetryLimit)
        frame = json.loads(base64.b64decode(fake.sent[0][1]))
        self.assertEqual(frame["data"]["cmds"][0]["data"]["segmentId"], [2])

    def test_readonly_wrapper_still_rejects_writes(self):
        with self.assertRaises(AttributeError):
            conn.ReadOnlyDevice(Fake()).set_value("127", "x")

    def test_changed_socket_blocks_send(self):
        worker, fake, device = self.worker()
        future = self.channel.request([2])
        fake.socket = object()
        worker._process_room_command(device)
        with self.assertRaises(mod.RoomControlError):
            future.result()
        self.assertEqual(fake.sent, [])

    def test_busy_blocks_send(self):
        worker, fake, device = self.worker()
        future = self.channel.request([2])
        fake.status_reply = {"dps": {"101": True, "105": "selectroom"}}
        worker._process_room_command(device)
        with self.assertRaises(mod.RoomControlError):
            future.result()
        self.assertEqual(fake.sent, [])

    def test_no_retry_capability_blocks_send(self):
        worker, fake, device = self.worker()
        future = self.channel.request([2])
        fake.set_sendRetryLimit = None
        worker._process_room_command(device)
        with self.assertRaises(mod.RoomControlError):
            future.result()
        self.assertEqual(fake.sent, [])

    def test_uncertain_reply_no_repeat(self):
        worker, fake, device = self.worker()
        future = self.channel.request([2])

        def send(dp, data):
            fake.sent.append((dp, data))
            return None

        fake.set_value = send
        worker._process_room_command(device)
        with self.assertRaises(mod.RoomControlError):
            future.result()
        worker._process_room_command(device)
        self.assertEqual(len(fake.sent), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
