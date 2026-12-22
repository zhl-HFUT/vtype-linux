"""Probe 持久连接：断线重连一次；超时、HTTP 错误和新连接失败不重发。不联网。"""
import http.client
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cloud'))
import 官方同步探针 as p


class Response:
    def __init__(self, status=200, data=b'ok'):
        self.status, self.data, self.headers = status, data, {}

    def read(self, limit):
        return self.data[:limit]


class Connection:
    def __init__(self, *results):
        self.results, self.requests, self.closed = list(results), 0, False

    def request(self, *_args):
        self.requests += 1

    def getresponse(self):
        result = self.results.pop(0)
        if isinstance(result, BaseException):
            raise result
        return result

    def close(self):
        self.closed = True


class ProbeConnectionTest(unittest.TestCase):
    def send(self, *connections, reused=None):
        probe = p.Probe.__new__(p.Probe)
        probe.conn = reused
        with mock.patch.object(p.http.client, 'HTTPSConnection', side_effect=connections) as factory:
            try:
                return probe, factory, probe.send('/api_v2', b'x', {})
            except Exception as error:
                return probe, factory, error

    def test_reuses_connection(self):
        connection = Connection(Response(), Response())
        probe, factory, _ = self.send(connection)
        self.assertIs(probe.conn, connection)
        self.assertEqual(probe.send('/api_v2', b'x', {})[0], b'ok')
        self.assertEqual((factory.call_count, connection.requests), (1, 2))

    def test_stale_connection_retried_once(self):
        stale, fresh = Connection(http.client.RemoteDisconnected()), Connection(Response())
        probe, _, result = self.send(fresh, reused=stale)
        self.assertEqual(result, (b'ok', '1'))
        self.assertTrue(stale.closed)
        self.assertIs(probe.conn, fresh)

    def test_retry_failure_raises(self):
        stale, fresh = Connection(ConnectionResetError()), Connection(ConnectionResetError())
        _, factory, result = self.send(fresh, reused=stale)
        self.assertIsInstance(result, ConnectionResetError)
        self.assertEqual(factory.call_count, 1)

    def test_timeout_not_resent(self):
        stale = Connection(TimeoutError())
        probe, factory, result = self.send(reused=stale)
        self.assertIsInstance(result, TimeoutError)
        self.assertEqual((factory.call_count, stale.requests, stale.closed, probe.conn), (0, 1, True, None))

    def test_http_error_raised_not_resent(self):
        connection = Connection(Response(502, b'bad gateway'))
        probe, factory, result = self.send(reused=connection)
        self.assertIsInstance(result, ConnectionError)
        self.assertEqual((factory.call_count, connection.requests, probe.conn), (0, 1, None))

    def test_new_connection_failure_not_retried(self):
        _, factory, result = self.send(Connection(http.client.RemoteDisconnected()))
        self.assertIsInstance(result, http.client.RemoteDisconnected)
        self.assertEqual(factory.call_count, 1)


if __name__ == '__main__':
    unittest.main()
