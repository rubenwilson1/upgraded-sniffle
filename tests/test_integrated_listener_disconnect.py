"""Outgoing ICY errors are isolated to the current listener, not the mount."""
import unittest
from unittest.mock import patch

import logging
import re

import logcats
import native_mixer
import server


class ListenerDisconnect(unittest.TestCase):
    def test_only_client_socket_is_closed_and_other_routes_keep_bytes(self):
        self.addCleanup(logcats.set_enabled,{})
        logcats.set_enabled({logcats.LISTENER_DIAGNOSTICS_KEY:True})
        previous_id = 0
        for error_type, level in ((ConnectionResetError,'INFO'), (ConnectionAbortedError,'INFO'),
                                  (BrokenPipeError,'INFO'), (TimeoutError,'INFO'), (RuntimeError,'ERROR')):
            for use_native_icy in (False,True):
                with self.subTest(error=error_type.__name__,native=use_native_icy):
                    if use_native_icy and not getattr(native_mixer._lib,'srb_icy_create',None):
                        continue
                    local=server.ServerPortInstance('127.0.0.1',0)
                    local._running=True
                    mount=local.register_mount({'mount':'/fixture'})
                    source=object()
                    self.assertTrue(mount.reserve_source(source) and mount.activate_source(source))
                    healthy=mount.add_listener()
                    distribution=[]
                    mount.distribution_sink=lambda _, chunk: distribution.append(chunk)
                    first=b'A'*1152
                    second=b'B'*1152
                    mount.broadcast(first,source=source)
                    class Socket:
                        closed=False
                        sent=0
                        def sendall(self,data):
                            self.sent+=1
                            if self.sent==2:
                                raise error_type('synthetic fixture')
                        def settimeout(self, timeout): pass
                        def close(self): self.closed=True
                    client=Socket()
                    def open_stream(metaint):
                        return native_mixer.NativeIcyStream(native_mixer._lib,metaint) if use_native_icy else None
                    with patch.object(server.NativeIcyStream,'open',side_effect=open_stream), self.assertLogs('server',level='DEBUG') as logs:
                        local._handle_listener(client,'GET','/fixture',{'icy-metadata':'1','user-agent':'Fixture\r\nPlayer\u202E  '+ 'a'*250,
                            'x-forwarded-for':'spoofed-origin','authorization':'token-no-log'},peer=('127.0.0.1',1111))
                    self.assertEqual(len(logs.records),2)
                    first_msg = logs.records[0].getMessage()
                    self.assertIn('Inicio de escucha: ',first_msg)
                    self.assertEqual(logs.records[-1].levelname,level)
                    self.assertEqual(bool(logs.records[-1].exc_info),level=='ERROR')
                    connection_id = int(re.search(r'conexión=(\d+)', first_msg)[1])
                    self.assertGreater(connection_id,previous_id)
                    previous_id = connection_id
                    if level=='INFO':
                        text = logs.records[-1].getMessage()
                        self.assertIn(f'Fin de escucha: conexión={connection_id}',text)
                        self.assertIn("IP=127.0.0.1 montaje='/fixture' agente='Fixture  Player",text)
                        self.assertIn('motivo='+error_type.__name__,text)
                        self.assertNotIn('spoofed-origin',text)
                        self.assertNotIn('token-no-log',text)
                        self.assertNotIn('\n',text)
                        self.assertNotIn('\u202E',text)
                        self.assertLess(len(text),310)
                    self.assertTrue(client.closed and local.is_running and mount.source_connected)
                    self.assertEqual(mount.listener_count(),1)
                    self.assertIs(mount.source_socket,source)
                    self.assertTrue(mount.broadcast(second,source=source))
                    self.assertEqual([healthy.get(timeout=.1),healthy.get(timeout=.1)],[first,second])
                    self.assertEqual(distribution,[first,second])
                    mount.remove_listener(healthy)

    def test_opt_in_only_and_user_agent_may_be_absent(self):
        self.addCleanup(logcats.set_enabled,{})
        logcats.set_enabled({})
        record = logging.LogRecord(logcats.LISTENER_LOGGER,logging.INFO,'',0,'fixture',(),None)
        self.assertFalse(logcats.CategoryFilter().filter(record))
        self.assertFalse(logging.getLogger(logcats.LISTENER_LOGGER).isEnabledFor(logging.INFO))
        logcats.set_enabled({logcats.LISTENER_DIAGNOSTICS_KEY:True})
        self.assertTrue(logcats.CategoryFilter().filter(record))
        with self.assertLogs(logcats.LISTENER_LOGGER,level='INFO') as log:
            server.ServerPortInstance._log_listener_connection(1,('::1',42),'/fixture',{},'envío de audio',TimeoutError())
        self.assertIn("IP=::1 montaje='/fixture' agente='no indicado'",log.output[0])
