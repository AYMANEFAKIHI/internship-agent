import { NextRequest, NextResponse } from "next/server";

// HTTP Basic auth with DASHBOARD_PASSWORD (single-user tool). Fails closed if unset.
export function middleware(req: NextRequest) {
  const pw = process.env.DASHBOARD_PASSWORD;
  if (!pw) return new NextResponse("DASHBOARD_PASSWORD not configured", { status: 503 });
  const auth = req.headers.get("authorization") ?? "";
  if (auth.startsWith("Basic ")) {
    const [, pass] = atob(auth.slice(6)).split(/:(.*)/s);
    if (pass === pw) return NextResponse.next();
  }
  return new NextResponse("Auth required", { status: 401, headers: { "WWW-Authenticate": 'Basic realm="internship-agent"' } });
}
export const config = { matcher: "/((?!_next/static|_next/image|favicon.ico).*)" };
