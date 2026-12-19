import http.client
import threading
import unittest
from http.server import ThreadingHTTPServer
from health import make_handler


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.token = 'test' * 10
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.token, lambda: {'online': True, 'latency_ms': 1}))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, path, method='GET', authorized=True):
        with_headers = {'Authorization': 'Bearer ' + self.token} if authorized else {}
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        try:
            conn.request(method, path, headers=with_headers)
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def test_status(self):
        status, body = self.request('/health')
        self.assertEqual(status, 200)
        self.assertIn(b'"online": true', body)

    def test_unauthorized(self):
        self.assertEqual(self.request('/health', authorized=False)[0], 401)

    def test_rejects_other_routes_and_post(self):
        self.assertEqual(self.request('/api/state')[0], 404)
        self.assertEqual(self.request('/health', method='POST')[0], 405)


if __name__ == '__main__':
    unittest.main()
