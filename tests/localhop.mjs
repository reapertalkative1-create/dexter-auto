// Route the desktop app's fixed loopback address to a test controller.
//
// The dashboard always asks for DEXTER at 127.0.0.1:18769, and while a test runs
// that address belongs to the installed copy. A test controller binds a free
// port instead, so the browser sends the app's requests here and this module
// forwards them. fetch() cannot be used: it rewrites the Host header and the
// controller refuses every name but its own, so the hop is a raw HTTP request
// that keeps 127.0.0.1:18769 while connecting to the test port. Playwright also
// drops the Sec-Fetch-* headers, which the controller uses to tell the embedded
// panel from the website, so the ones Chromium really sends are put back.
import {request as httpRequest} from "node:http";

export const APP = "http://127.0.0.1:18769";
// Pages DEXTER's own window loads top-level, not inside the Worker's iframe.
const WINDOW_PAGES = ["/desktop/panel", "/desktop/control"];

function hop(port, path, method, headers, body) {
  // Interception drops Content-Length, so a JSON POST would reach the controller
  // as an empty body and be rejected. Declare the size of what is actually sent.
  if (body) headers = {...headers, "content-length": String(Buffer.byteLength(body))};
  return new Promise((resolve, reject) => {
    const send = httpRequest({host: "127.0.0.1", port, path, method,
      headers: {...headers, host: "127.0.0.1:18769"}},
    res => {
      const chunks = [];
      res.on("data", c => chunks.push(c));
      res.on("end", () => resolve({res, body: Buffer.concat(chunks)}));
    });
    send.on("error", reject);
    if (body) send.write(body);
    send.end();
  });
}

export async function attachLocal(context, {origin, port, dest = "iframe"}) {
  await context.route(APP + "/**", async route => {
    const req = route.request(), u = new URL(req.url()), headers = req.headers();
    if (WINDOW_PAGES.includes(u.pathname)) {
      if (dest === "document") {
        // DEXTER.exe's own window: WebView2 loads the page top-level itself.
        headers["sec-fetch-dest"] = "document";
        headers["sec-fetch-site"] = "none";
        delete headers["origin"];
      } else {
        // Loaded into an iframe owned by the Worker.
        headers["sec-fetch-dest"] = "iframe";
        headers["sec-fetch-site"] = "cross-site";
        headers["origin"] = origin;
      }
    } else if (!headers["sec-fetch-site"]) {
      // Everything the page then asks for comes from its own origin, which is
      // what lets it trade a grant for a fresh token.
      headers["sec-fetch-dest"] = "empty";
      headers["sec-fetch-site"] = u.pathname === "/desktop/ready" ? "cross-site" : "same-origin";
    }
    const body = req.method() === "GET" || req.method() === "HEAD" ? undefined : req.postData();
    try {
      const {res, body: payload} = await hop(port, u.pathname + u.search, req.method(), headers, body);
      const reply = {};
      for (const [k, v] of Object.entries(res.headers)) reply[k] = Array.isArray(v) ? v.join(", ") : v;
      await route.fulfill({status: res.statusCode, headers: reply, body: payload});
    } catch (e) {
      await route.abort();
    }
  });
}
