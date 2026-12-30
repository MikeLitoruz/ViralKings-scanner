"""Private, per-Finder Playwright MCP extension connection. No VideOps runtime access."""
import json, os, queue, re, subprocess, threading
from finder_setup import RUNTIME, PROFILE, token
from lens import brave_path


_session = threading.RLock()
_active = None
_ready = threading.Event()
_ready.set()


def run_in_finder(body):
    """Serialize short post lookups with Qwen's extension calls."""
    _ready.wait()
    with _session:
        if _active is not None:
            return _active.run(body)
        client=Connection()
        try:
            client.start()
            return client.run(body)
        finally:
            client.close()


class Connection:
    def __init__(self):
        self.process=None
        self.responses=queue.Queue()
        self.seq=0

    def start(self):
        if not (PROFILE/'Default').is_dir():
            raise RuntimeError('Finder extension setup required')
        env={k:v for k,v in os.environ.items() if k.upper() in
             'SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC PATH PATHEXT TEMP TMP USERPROFILE LOCALAPPDATA APPDATA PROGRAMFILES PROGRAMFILES(X86)'.split()}
        env.update(PLAYWRIGHT_MCP_EXTENSION_TOKEN=token(), PLAYWRIGHT_MCP_RESUME_SESSION='1',
                   PLAYWRIGHT_MCP_SESSION_NAME='Source Finder',PLAYWRIGHT_MCP_SESSION_COLOR='green')
        config=PROFILE/'finder-mcp.json'
        config.write_text(json.dumps(dict(extension=True,webmcp=False,saveSession=False,
            console=dict(level='none'),codegen='none',snapshotMode='none',imageResponses='omit',
            timeouts=dict(action=15000,navigation=30000,settle=0),
            browser=dict(userDataDir=str(PROFILE),launchOptions=dict(executablePath=str(brave_path()))))),encoding='utf8')
        args=[str(RUNTIME/'node.exe'),str(RUNTIME/'node_modules/@playwright/mcp/cli.js'),
              '--extension','--resume-session','--session-name','Source Finder','--session-color','green',
              '--config',str(config),'--profile-dir-name','Default','--no-webmcp','--snapshot-mode','none','--timeout-settle','0']
        self.process=subprocess.Popen(args,cwd=RUNTIME,env=env,stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        threading.Thread(target=self.reader,daemon=True).start()
        self.rpc('initialize',dict(protocolVersion='2024-11-05',capabilities={},clientInfo=dict(name='Source Finder',version='1')))
        self.send(dict(method='notifications/initialized'))

    def send(self,data):
        self.process.stdin.write(json.dumps(dict(jsonrpc='2.0',**data)).encode()+b'\n')
        self.process.stdin.flush()

    def reader(self):
        try:
            for line in self.process.stdout:
                msg=json.loads(line)
                if 'id' not in msg:continue
                if 'method' in msg:
                    self.send(dict(id=msg['id'],result={}) if msg['method']=='ping' else
                              dict(id=msg['id'],error=dict(code=-32601,message='Unsupported')))
                else:self.responses.put(msg)
        finally:
            self.responses.put(None)

    def rpc(self,method,params):
        with _session:
            return self._request(method,params)

    def _request(self,method,params):
        self.seq+=1
        self.send(dict(id=self.seq,method=method,params=params))
        msg=self.responses.get(timeout=125)
        if not msg or msg.get('id')!=self.seq or 'error' in msg:
            raise ConnectionError('Finder extension disconnected')
        return msg['result']

    def run(self,body):
        code='async (page)=>{'+body+'}'
        data=self.rpc('tools/call',dict(name='browser_run_code_unsafe',arguments=dict(code=code)))
        if not data.get('isError'):
            for block in data.get('content',[]):
                m=re.search(r'^### Result\s*\n(.*?)(?=\n### |\Z)',block.get('text',''),re.S|re.M)
                if m:return json.loads(m.group(1).strip())
        raise ConnectionError('Finder extension action failed')

    def reserve(self):
        # Keep the attachment picker on Qwen's own tab until send completes.
        _ready.clear()

    def share(self):
        global _active
        with _session:
            _active=self
            _ready.set()

    def close(self):
        global _active
        with _session:
            if _active is self:
                _active=None
            try:
                self._shutdown()
            finally:
                _ready.set()

    def _shutdown(self):
        if self.process:
            try:self.process.stdin.close()
            except OSError:pass
            try:self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                # Bound teardown of our own MCP helper, never terminate Brave.
                self.process.terminate()
                self.process.wait(timeout=5)


if __name__=='__main__':
    client=Connection()
    try:
        client.start()
        print('Finder connected',client.run("return {connected:true,qwen:page.context().pages().some(p=>p.url().startsWith('https://chat.qwen.ai/'))}"))
    finally:client.close()
