import os
import sys

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("license_server.main:app_factory", factory=True, host=os.environ.get("LICENSE_HOST", "127.0.0.1"),
                port=int(os.environ.get("LICENSE_PORT", "8480")), proxy_headers=False, access_log=False)
