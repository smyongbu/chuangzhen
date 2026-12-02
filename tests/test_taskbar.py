"""任务栏四边、负坐标及服务生命周期回归。"""
import tempfile
import unittest
from window_manager.boundary import avoid_taskbar, contain
from window_manager.service import Service
from test_backend import FakeNative, SCREEN, rule, window

class TaskbarNative(FakeNative):
    def apply(self, identity, geometry, boundary_screen_id=None, avoid_taskbar_screen_id=None):
        if boundary_screen_id: geometry=contain(geometry,SCREEN)
        if avoid_taskbar_screen_id: geometry=avoid_taskbar(geometry,SCREEN)
        return super().apply(identity,geometry)

class TaskbarTests(unittest.TestCase):
    def test_all_edges_and_negative_coordinates(self):
        for x,y in [(0,0),(-1920,-1080)]:
            screen={**SCREEN,"x":x,"y":y}
            for edge in ("left","top","right","bottom"):
                work=dict(x=x,y=y,width=1920,height=1080)
                if edge=="left": work.update(x=x+48,width=1872)
                if edge=="right": work["width"]=1872
                if edge=="top": work.update(y=y+48,height=1032)
                if edge=="bottom": work["height"]=1032
                screen["work"]=work
                for width,height in [(600,400),(5000,5000)]:
                    for px,py in [(-5000,-5000),(5000,5000)]:
                        result=avoid_taskbar(dict(x=px,y=py,width=width,height=height),screen)
                        if edge=="left": self.assertGreaterEqual(result["x"],work["x"])
                        if edge=="top": self.assertGreaterEqual(result["y"],work["y"])
                        if edge=="right": self.assertLessEqual(result["x"]+result["width"],work["x"]+work["width"])
                        if edge=="bottom": self.assertLessEqual(result["y"]+result["height"],work["y"]+work["height"])
                        self.assertEqual(avoid_taskbar(result,screen),result)

    def test_unreserved_edges_and_autohide(self):
        value=dict(x=-100,y=-100,width=800,height=600)
        self.assertEqual(avoid_taskbar(value,SCREEN),value)
        self.assertEqual(avoid_taskbar(value,{**SCREEN,"work":SCREEN}),value)

    def test_service_apply_batch_undo_isolation_and_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            service=Service(directory,native=TaskbarNative())
            try:
                first,second=service.native.enumerate();identity=first["id"]
                self.assertTrue(service.set_taskbar_avoidance(identity,"primary")["ok"])
                self.assertEqual(service.native.read(identity)["value"],first["value"])
                self.assertFalse(service.set_taskbar_avoidance(identity,12)["ok"])
                self.assertFalse(service.set_taskbar_avoidance(identity,"missing")["ok"])
                self.assertFalse(service.set_taskbar_avoidance("closed","primary")["ok"])
                self.assertEqual(service.read_window(second["id"])["data"]["avoidTaskbarScreenId"], "primary")
                self.assertTrue(service.set_boundary(identity,None)["ok"])
                outside=dict(x=-100,y=1000,width=600,height=400)
                self.assertTrue(service.apply_window(identity,outside)["ok"])
                self.assertEqual(service.native.read(identity)["value"],dict(x=-100,y=640,width=600,height=400))
                self.assertTrue(service.arrange([rule(first,outside)])["data"]["success"])
                self.assertTrue(service.undo_window(identity)["ok"])
                self.assertEqual(service.list_windows()["data"]["windows"][0]["avoidTaskbarScreenId"],"primary")
                new=window("new-life",first["title"]);service.native.items[new["id"]]=new
                self.assertEqual(service.read_window(new["id"])["data"]["avoidTaskbarScreenId"], "primary")
                self.assertTrue(service.set_taskbar_avoidance(identity,None)["ok"])
                self.assertIsNone(service.read_window(identity)["data"]["avoidTaskbarScreenId"])
            finally: service.close()
            service=Service(directory,native=TaskbarNative())
            try:self.assertEqual(service.read_window(first["id"])["data"]["avoidTaskbarScreenId"], "primary")
            finally:service.close()
