import ast
import json
import logging
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]


def load_methods(filename, class_name, names, **scope):
    cls = next(node for node in ast.parse((ROOT / filename).read_text(encoding='utf-8')).body
               if isinstance(node, ast.ClassDef) and node.name == class_name)
    methods = [node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name in names]
    assert len(methods) == len(names)
    exec(compile(ast.Module(body=methods, type_ignores=[]), str(ROOT / filename), 'exec'), scope)
    return SimpleNamespace(**{method: scope[method] for method in names})


class ServerConfigSaveTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name, 'server_config.json')
        self.path.write_bytes(b'{"previous":true}')
        self.legacy = self.path.with_suffix('.json.tmp')
        self.legacy.mkdir()  # deliberately not writable as the former fixed temp file
        methods = load_methods('server.py', 'IntegratedRadioServerManager',
                               ('save_config', 'ensure_running_for_encoder'),
                               SERVER_CONFIG_PATH=str(self.path), json=json, logging=logging,
                               os=os, sys=sys, tempfile=tempfile, _normalize_mount=lambda value: value)
        self.cfg = dict(enabled=True, port=8000, mount='/one', max_listeners=50,
                        http_auth_enabled=False, http_auth_users={}, station_name='Test', codec='MP3', bitrate=128)
        self.start = Mock(return_value=(True, 'ok'))
        self.before = {'existing': {'mount': '/other'}}
        self.mgr = SimpleNamespace(default_bind_host='127.0.0.1', default_max_listeners=100,
                                   _encoder_configs=dict(self.before), tls_configs={}, distribution_config={},
                                   get_config_for_encoder=lambda enc: dict(self.cfg), _encoder_key=lambda enc: 'new',
                                   start_for_encoder=self.start)
        self.mgr.save_config = lambda **kw: methods.save_config(self.mgr, **kw)
        self.ensure = lambda: methods.ensure_running_for_encoder(self.mgr, SimpleNamespace())

    def test_writes_with_stale_fixed_temporary_path(self):
        self.assertEqual(self.ensure(), (True, 'ok'))
        self.assertEqual(json.loads(self.path.read_text(encoding='utf-8'))['encoders']['new'], self.cfg)
        self.assertEqual(self.mgr._encoder_configs['new'], self.cfg)
        self.assertTrue(self.legacy.is_dir())
        self.assertEqual(set(self.path.parent.iterdir()), {self.path, self.legacy})
        self.start.assert_called_once()

    def test_denied_replace_preserves_saved_and_live_config(self):
        with patch.object(os, 'replace', side_effect=PermissionError('blocked')), self.assertLogs(level='ERROR'):
            with self.assertRaises(PermissionError):
                self.ensure()
        self.assertEqual(self.path.read_bytes(), b'{"previous":true}')
        self.assertEqual(self.mgr._encoder_configs, self.before)
        self.assertEqual(set(self.path.parent.iterdir()), {self.path, self.legacy})
        self.start.assert_not_called()

    def test_denied_temp_creation_preserves_saved_and_live_config(self):
        with patch.object(tempfile, 'NamedTemporaryFile', side_effect=PermissionError('blocked')), self.assertLogs(level='ERROR'):
            with self.assertRaises(PermissionError):
                self.ensure()
        self.assertEqual(self.path.read_bytes(), b'{"previous":true}')
        self.assertEqual(self.mgr._encoder_configs, self.before)
        self.start.assert_not_called()


class TwoEncoderStoreTests(unittest.TestCase):
    def setUp(self):
        import threading
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root=Path(folder.name)
        self.encoder_path=self.root/'encoders_config.json'
        self.server_path=self.root/'server_config.json'
        self.encoder_path.write_text('[{"name":"Anterior"}]',encoding='utf-8')
        self.server_path.write_text('{"encoders":{"other":{"mount":"/activo"}}}',encoding='utf-8')
        self.active=SimpleNamespace(name='other',is_connected=True,disconnect=Mock(),to_dict=lambda:{'name':'other'})
        self.enc=SimpleNamespace(name='Prueba',port=8040,mount='/prueba',codec='MP3',bitrate=128,
                                 is_connected=False,disconnect=Mock(),to_dict=lambda:{'name':'Prueba','port':8040})
        self.encoders=SimpleNamespace(_save_lock=threading.RLock(),encoders=[self.active,self.enc])
        encoder_save=load_methods('stream_encoder.py','EncoderManager',('save',),ENCODERS_JSON_PATH=str(self.encoder_path),
                                  json=json,logging=logging,os=os,sys=sys).save
        self.save_encode=lambda:encoder_save(self.encoders)
        self.start=Mock(return_value=(True,'ok'))
        manager_save=load_methods('server.py','IntegratedRadioServerManager',('save_config','ensure_running_for_encoder'),
                                  SERVER_CONFIG_PATH=str(self.server_path),json=json,logging=logging,os=os,sys=sys,
                                  _normalize_mount=lambda value:value)
        self.servers=SimpleNamespace(default_bind_host='127.0.0.1',default_max_listeners=100,
                                     _encoder_configs={'other':{'mount':'/activo'}},tls_configs={},distribution_config={},
                                     _encoder_key=lambda encoder:encoder.name,start_for_encoder=self.start,
                                     get_config_for_encoder=lambda encoder:dict(enabled=True,port=8040,mount='/prueba',
                                        max_listeners=10,http_auth_enabled=False,http_auth_users={}))
        self.servers.save_config=lambda **kw:manager_save.save_config(self.servers,**kw)
        self.ensure=lambda:manager_save.ensure_running_for_encoder(self.servers,self.enc)

    def test_encoder_json_can_persist_while_other_server_file_is_denied(self):
        original_server=self.server_path.read_bytes()
        real_replace=os.replace
        def deny_server_only(src,dst):
            if Path(dst)==self.server_path:
                raise PermissionError('server destination unavailable')
            return real_replace(src,dst)
        with patch.object(os,'replace',side_effect=deny_server_only),self.assertLogs(level='ERROR'):
            self.assertTrue(self.save_encode())
            with self.assertRaises(PermissionError):
                self.ensure()
        self.assertEqual(json.loads(self.encoder_path.read_text())[1]['port'],8040)
        self.assertEqual(self.server_path.read_bytes(),original_server)
        self.assertEqual(self.servers._encoder_configs,{'other':{'mount':'/activo'}})
        self.assertEqual(set(self.root.iterdir()),{self.server_path,self.encoder_path})
        self.start.assert_not_called()
        self.assertTrue(self.active.is_connected)
        self.active.disconnect.assert_not_called()

    def test_encoder_final_denied_preserves_previous_bytes_and_leaves_active_state(self):
        original=self.encoder_path.read_bytes()
        with patch.object(os,'replace',side_effect=PermissionError('encoder destination unavailable')),self.assertLogs(level='ERROR'):
            self.assertFalse(self.save_encode())
        self.assertEqual(self.encoder_path.read_bytes(),original)
        self.assertEqual(self.enc.port,8040)  # Runtime fields are not proof of a saved edit.
        self.assertTrue(self.active.is_connected)
        self.active.disconnect.assert_not_called()

    def test_two_legacy_temporaries_no_longer_block_either_save(self):
        for path in (self.encoder_path,self.server_path):
            path.with_suffix('.json.tmp').mkdir()
        self.assertTrue(self.save_encode())
        self.assertEqual(self.ensure(),(True,'ok'))
        self.assertEqual(json.loads(self.encoder_path.read_text(encoding='utf-8'))[1]['port'],8040)
        self.assertEqual(json.loads(self.server_path.read_text(encoding='utf-8'))['encoders']['Prueba']['port'],8040)
        self.assertTrue(all(path.with_suffix('.json.tmp').is_dir() for path in (self.encoder_path,self.server_path)))
        self.active.disconnect.assert_not_called()

    @unittest.skipUnless(sys.platform == 'win32', 'real Windows file share modes')
    def test_windows_real_legacy_handles_and_denied_final_replace(self):
        import ctypes
        from ctypes import wintypes
        from contextlib import ExitStack

        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = (wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                           wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE)
        create.restype = wintypes.HANDLE
        close = kernel.CloseHandle
        close.argtypes = (wintypes.HANDLE,)

        def lock(stack, path):
            # Allow other readers only, not writes and not delete/replace.
            handle = create(str(path),0x80000000,1,None,3,0x80,None)
            if handle == ctypes.c_void_p(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
            stack.callback(close,handle)

        legacy = [path.with_suffix('.json.tmp') for path in (self.encoder_path,self.server_path)]
        with ExitStack() as stack:
            for path in legacy:
                path.write_bytes(b'untouched')
                lock(stack,path)
                with self.assertRaises(PermissionError):
                    path.write_bytes(b'not allowed')
            self.assertTrue(self.save_encode())
            self.assertEqual(self.ensure(),(True,'ok'))
        baseline = {path:path.read_bytes() for path in (self.encoder_path,self.server_path)}
        with ExitStack() as stack, self.assertLogs(level='ERROR'):
            for path in baseline:
                lock(stack,path)
            self.assertFalse(self.save_encode())
            with self.assertRaises(PermissionError):
                self.ensure()
        self.assertEqual({path:path.read_bytes() for path in baseline},baseline)
        self.assertTrue(all(path.read_bytes()==b'untouched' for path in legacy))
        self.assertEqual(set(self.root.glob('*.tmp')),set(legacy))
        self.active.disconnect.assert_not_called()
