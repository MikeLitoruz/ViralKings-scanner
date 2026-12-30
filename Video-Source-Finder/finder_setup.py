"""Finder-only Windows credential and native extension setup."""
import ctypes as c
from ctypes import wintypes as w
import os, re
from pathlib import Path

PROFILE=Path(os.environ['LOCALAPPDATA'])/'VideoSourceFinderClean'/'source-finder-extension'
RUNTIME=Path(__file__).resolve().parent/'finder-extension'
TARGET='VideoSourceFinder/Playwright/SourceFinder/v1'
ID='mmlmfjhmonkocbjadbfplnigmagldckm'


class Credential(c.Structure):
    _fields_=[('Flags',w.DWORD),('Type',w.DWORD),('TargetName',w.LPWSTR),
              ('Comment',w.LPWSTR),('LastWritten',w.FILETIME),('Size',w.DWORD),
              ('Blob',c.c_void_p),('Persist',w.DWORD),('Count',w.DWORD),
              ('Attributes',c.c_void_p),('Alias',w.LPWSTR),('UserName',w.LPWSTR)]


api=c.WinDLL('advapi32',use_last_error=True)
api.CredReadW.argtypes=[w.LPCWSTR,w.DWORD,w.DWORD,c.POINTER(c.POINTER(Credential))]
api.CredWriteW.argtypes=[c.POINTER(Credential),w.DWORD]
api.CredFree.argtypes=[c.c_void_p]


def token():
    ptr=c.POINTER(Credential)()
    if not api.CredReadW(TARGET,1,0,c.byref(ptr)):
        raise RuntimeError('Finder extension setup required')
    try:
        return c.string_at(ptr.contents.Blob,ptr.contents.Size).decode('ascii')
    finally:
        api.CredFree(ptr)


def store(value):
    if not re.fullmatch('[A-Za-z0-9_-]{16,256}',value):
        raise ValueError()
    buf=c.create_string_buffer(value.encode('ascii'))
    try:
        item=Credential(Type=1,TargetName=TARGET,UserName='Source Finder',Persist=2,
                        Blob=c.addressof(buf),Size=len(value))
        if not api.CredWriteW(c.byref(item),0) or token()!=value:
            raise OSError()
    finally:
        c.memset(c.addressof(buf),0,len(buf))


if __name__=='__main__':
    import tkinter as tk
    from tkinter import ttk
    from subprocess import Popen
    from lens import brave_path
    window=tk.Tk()
    window.title('Source Finder | Playwright')
    window.attributes('-topmost',True)
    box=ttk.Frame(window,padding=22)
    box.pack()
    ttk.Label(box,text='Source Finder — eigen Brave-profiel',font=('Segoe UI',14,'bold')).pack(anchor='w')
    ttk.Label(box,text='Gebruik alleen de Playwright-token van dit nieuwe Finder-profiel.\nDe token wordt lokaal opgeslagen in Windows Referentiebeheer.').pack(pady=10)
    def open_page(url):
        Popen([brave_path(),'--user-data-dir='+str(PROFILE),'--profile-directory=Default',url])
    ttk.Button(box,text='1. Installeer Playwright',command=lambda:open_page('https://chromewebstore.google.com/detail/playwright-extension/'+ID)).pack(fill='x')
    ttk.Button(box,text='2. Toegang tot bestands-URL’s inschakelen',command=lambda:open_page('brave://extensions/?id='+ID)).pack(fill='x')
    ttk.Label(box,text='3. Plak de verbindingstoken uit de extensie').pack(anchor='w',pady=8)
    field=ttk.Entry(box,show='*',width=50)
    field.pack(fill='x')
    label=ttk.Label(box,text='')
    def submit():
        try:
            store(field.get().strip().removeprefix('PLAYWRIGHT_MCP_EXTENSION_TOKEN=').strip())
        except Exception:
            label.configure(text='Opslaan mislukt. Controleer de Finder-token.')
            return
        field.delete(0,'end')
        label.configure(text='Opgeslagen. Je kunt dit venster sluiten.')
        window.after(1800,window.destroy)
    ttk.Button(box,text='Opslaan',command=submit).pack(fill='x',pady=8)
    label.pack()
    window.mainloop()
