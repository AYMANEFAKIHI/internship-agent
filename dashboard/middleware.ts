import { NextRequest, NextResponse } from "next/server";

// HTTP Basic auth with DASHBOARD_PASSWORD (single-user tool). Fails closed if unset.
// Constant-time comparison, and a malformed Authorization header is a plain 401 (never a 500).
function same(a: string, b: string): boolean {
  const x = new TextEncoder().encode(a), y = new TextEncoder().encode(b);
  let d = x.length ^ y.length;
  for (let i = 0; i < Math.max(x.length, y.length); i++) d |= (x[i] ?? 0) ^ (y[i] ?? 0);
  return d === 0;
}

export function middleware(req: NextRequest) {
  const pw = process.env.DASHBOARD_PASSWORD;
  if (!pw) return new NextResponse("DASHBOARD_PASSWORD not configured", { status: 503 });
  const auth = req.headers.get("authorization") ?? "";
  if (auth.startsWith("Basic ")) {
    try {
      const [, pass] = atob(auth.slice(6)).split(/:(.*)/s);
      if (pass !== undefined && same(pass, pw)) return NextResponse.next();
    } catch { /* malformed base64 -> falls through to 401 */ }
  }
  return new NextResponse("Auth required", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="internship-agent"' } });
}
export const config = { matcher: "/((?!_next/static|_next/image|favicon.ico).*)" };
