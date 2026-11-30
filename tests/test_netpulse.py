import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

from netpulse.main import create_app, demo_snapshot
from netpulse.probe import Result, ping, tcp, validate_address
from netpulse.store import Store, summarize, RETENTION

class ProbeTests(unittest.TestCase):
    def test_local_address_policy(self):
        for address in ("127.0.0.1", "192.168.1.22", "10.0.0.1", "172.16.2.3", "::1", "fd00::12"):
            self.assertEqual(validate_address(address), address)
        for address in ("8.8.8.8", "example.com", "169.254.169.254", "224.0.0.1", "192.168.1.1;whoami"):
            with self.assertRaises(ValueError):
                validate_address(address)

    @patch("netpulse.probe.subprocess.run")
    def test_ping_parses_latency(self, run):
        run.return_value=subprocess.CompletedProcess([],0,"64 bytes time=2.45 ms","")
        self.assertEqual(ping("127.0.0.1"), Result("up", 2.45, "ICMP reply received."))
        self.assertIsInstance(run.call_args.args[0], list)

    @patch("netpulse.probe.subprocess.run")
    def test_windows_unreachable_not_up(self, run):
        run.return_value=subprocess.CompletedProcess([],0,"Reply from 192.168.1.1: Destination host unreachable.","")
        self.assertEqual(ping("192.168.1.2").status,"down")

    @patch("netpulse.probe.subprocess.run", side_effect=FileNotFoundError)
    def test_missing_ping_is_error(self, _):
        self.assertEqual(ping("127.0.0.1").status,"error")

    @patch("netpulse.probe.subprocess.run")
    def test_less_than_latency(self, run):
        run.return_value=subprocess.CompletedProcess([],0,"Antwort: Zeit<1ms","")
        self.assertIsNone(ping("127.0.0.1").latency_ms)
        self.assertEqual(ping("127.0.0.1").status,"up")

    def test_real_local_tcp(self):
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as server:
            server.bind(("127.0.0.1",0));server.listen(1)
            result=tcp("127.0.0.1",server.getsockname()[1])
            self.assertEqual(result.status,"up")
            self.assertIsNotNone(result.latency_ms)

class HistoryTests(unittest.TestCase):
    def test_summary_excludes_probe_errors(self):
        records=[{"ts":1,"status":"up","latency_ms":10,"detail":""},
                 {"ts":2,"status":"down","latency_ms":None,"detail":""},
                 {"ts":3,"status":"error","latency_ms":None,"detail":""},
                 {"ts":4,"status":"up","latency_ms":20,"detail":""},
                 {"ts":5,"status":"down","latency_ms":None,"detail":""},
                 {"ts":6,"status":"up","latency_ms":30,"detail":""}]
        snapshot=summarize([{"id":"1","name":"router"}],{"1":records},24,6)
        device=snapshot["devices"][0]
        self.assertEqual(device["success_ratio"],60.0)
        self.assertEqual(device["average_latency"],20.0)
        self.assertEqual(snapshot["incidents"][0]["state"],"recovered")
        self.assertEqual(snapshot["incidents"][1]["state"],"unknown")

    def test_demo_has_distinct_simulated_records(self):
        result=demo_snapshot(24)
        self.assertTrue(result["demo"])
        self.assertEqual(len(result["devices"]),5)
        self.assertTrue(any(i["state"]=="ongoing" for i in result["incidents"]))

    def test_store_persistence_retention_and_delete(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"monitor.db"
            store=Store(path);store.setup()
            device=store.add({"name":"router","address":"192.168.1.1","method":"icmp","port":None})
            now=time.time()
            store.record(device["id"],Result("up",1.2,"ok"),now-RETENTION-30)
            store.record(device["id"],Result("down",None,"fail"),now)
            store.prune(now)
            with store.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM measurements").fetchone()[0],1)
            restored=Store(path)
            self.assertEqual(restored.snapshot(24)["devices"][0]["latest"]["status"],"down")
            restored.remove(device["id"])
            with restored.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM measurements").fetchone()[0],0)

class APITests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.app=create_app(Path(self.folder.name)/"test.db",scheduler=False)
        self.client=TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.folder.cleanup)
        self.addCleanup(self.client.__exit__,None,None,None)

    def test_home_demo_and_empty_live(self):
        self.assertIn("NetPulse",self.client.get("/").text)
        self.assertTrue(self.client.get("/api/demo").json()["demo"])
        self.assertEqual(self.client.get("/api/snapshot").json()["devices"],[])

    def test_add_probe_snapshot_delete(self):
        response=self.client.post("/api/devices",json={"name":"Router","address":"192.168.0.1","method":"icmp"})
        self.assertEqual(response.status_code,201)
        device=response.json()
        with patch("netpulse.main.check",return_value=Result("up",4.25,"ok")):
            self.assertEqual(self.client.post("/api/check").status_code,200)
        live=self.client.get("/api/snapshot").json()
        self.assertEqual(live["devices"][0]["latest"]["latency_ms"],4.25)
        self.assertEqual(live["devices"][0]["success_ratio"],100)
        self.assertEqual(self.client.delete("/api/devices/"+device["id"]).status_code,204)
        self.assertEqual(self.client.get("/api/snapshot").json()["devices"],[])

    def test_reject_public_address_and_missing_tcp_port(self):
        self.assertEqual(self.client.post("/api/devices",json={"name":"External","address":"8.8.8.8"}).status_code,422)
        self.assertEqual(self.client.post("/api/devices",json={"name":"Local","address":"127.0.0.1","method":"tcp"}).status_code,422)

    def test_duplicate_name(self):
        data={"name":"Router","address":"192.168.0.1"}
        self.assertEqual(self.client.post("/api/devices",json=data).status_code,201)
        self.assertEqual(self.client.post("/api/devices",json=data).status_code,409)
