"""禁止出界的计算和服务路由回归；配置、窗口均为隔离替身。"""
from copy import deepcopy
import tempfile
import unittest
from window_manager.boundary import contain
from window_manager.service import Service
from test_backend import FakeNative, SCREEN, window, rule


class BoundaryNative(FakeNative):
    def apply(self, identity, geometry, boundary_screen_id=None, **options):
        if boundary_screen_id:
            geometry = contain(geometry, SCREEN)
        return super().apply(identity, geometry)


class BoundaryTests(unittest.TestCase):
    def test_four_edges_negative_screen_and_oversize(self):
        for screen in [SCREEN, {**SCREEN, "x": -1920, "y": -1080}]:
            for x in [-5000, 0, 5000]:
                for y in [-5000, 0, 5000]:
                    for width, height in [(1,1),(600,400),(5000,5000)]:
                        value=contain(dict(x=x,y=y,width=width,height=height),screen)
                        self.assertGreaterEqual(value["x"],screen["x"])
                        self.assertGreaterEqual(value["y"],screen["y"])
                        self.assertLessEqual(value["x"]+value["width"],screen["x"]+screen["width"])
                        self.assertLessEqual(value["y"]+value["height"],screen["y"]+screen["height"])
                        self.assertEqual(contain(value,screen),value)

    def test_service_toggle_isolation_refresh_batch_undo_and_invalid_screen(self):
        with tempfile.TemporaryDirectory() as directory:
            native=BoundaryNative()
            service=Service(directory,native=native)
            try:
                first, second=native.enumerate()
                identity=first["id"]
                self.assertTrue(service.set_boundary(identity,"primary")["ok"])
                self.assertEqual(native.read(identity)["value"],first["value"])
                self.assertEqual(service.read_window(second["id"])["data"]["boundaryScreenId"], "primary")
                self.assertFalse(service.set_boundary(identity,42)["ok"])
                self.assertFalse(service.set_boundary(identity,"missing")["ok"])
                self.assertFalse(service.set_boundary("closed","primary")["ok"])
                self.assertEqual(service.list_windows()["data"]["windows"][0]["boundaryScreenId"],"primary")
                outside={"x":5000,"y":5000,"width":800,"height":600}
                self.assertTrue(service.apply_window(identity,outside)["ok"])
                self.assertEqual(native.read(identity)["value"],contain(outside,SCREEN))
                native.items[identity]["value"]={"x":-100,"y":30,"width":640,"height":480}
                self.assertTrue(service.arrange([rule(first,outside)])["ok"])
                self.assertTrue(service.undo_window(identity)["ok"])
                self.assertEqual(native.read(identity)["value"]["x"],0)
                self.assertTrue(service.set_boundary(identity,None)["ok"])
                self.assertIsNone(service.read_window(identity)["data"]["boundaryScreenId"])
            finally: service.close()

    def test_lifecycle_and_restart_do_not_inherit_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            native=BoundaryNative(); service=Service(directory,native=native)
            first=native.enumerate()[0]
            service.set_boundary(first["id"],"primary")
            new=window("1:1:1:new-life",first["title"])
            native.items[new["id"]]=new
            self.assertEqual(service.read_window(new["id"])["data"]["boundaryScreenId"], "primary")
            service.close()
            service=Service(directory,native=BoundaryNative())
            try:self.assertEqual(service.read_window(first["id"])["data"]["boundaryScreenId"], "primary")
            finally:service.close()
