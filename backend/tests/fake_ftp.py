"""A tiny FTP server for tests: login, CWD, STOR, RETR and DELE of files kept in memory."""

import socket
import threading


class FakeFtp:
    def __init__(self, cut: int = 0):
        self.files: dict[str, bytes] = {}
        self.folders = {"/"}
        self.cut = cut                          # bytes lost from every upload
        self.commands: list[str] = []
        self.sock = socket.create_server(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        self.sock.close()

    def _serve(self):
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            threading.Thread(target=self._client, args=(conn,), daemon=True).start()

    def _client(self, conn):
        cwd, passive = "", None

        def say(line):
            conn.sendall(f"{line}\r\n".encode())
        with conn, conn.makefile("r", encoding="latin-1", newline="\r\n") as lines:
            say("220 fake C64")
            for line in lines:
                cmd, _, arg = line.strip().partition(" ")
                self.commands.append(cmd)
                if cmd == "USER":
                    say("331 password?")
                elif cmd == "PASS":
                    say("230 ok")
                elif cmd == "CWD":
                    if len(self.folders) > 1 and (arg.rstrip("/") or "/") not in self.folders:
                        say("550 no such folder")
                        continue
                    cwd = arg.rstrip("/")
                    say("250 ok")
                elif cmd == "TYPE":
                    say("200 ok")
                elif cmd == "PASV":
                    passive = socket.create_server(("127.0.0.1", 0))
                    p = passive.getsockname()[1]
                    say(f"227 passive (127,0,0,1,{p // 256},{p % 256})")
                elif cmd == "MKD":
                    self.folders.add(f"{cwd}/{arg}")
                    say("257 made")
                elif cmd == "RETR" and f"{cwd}/{arg}" not in self.files:
                    say("550 no such file")
                elif cmd in ("STOR", "RETR", "LIST"):
                    data, _ = passive.accept()
                    say("150 go")
                    with data:
                        if cmd == "STOR":
                            got = b"".join(iter(lambda d=data: d.recv(65536), b""))
                            self.files[f"{cwd}/{arg}"] = got[:len(got) - self.cut]
                        elif cmd == "LIST":
                            for f in sorted(x for x in self.folders if x != "/" and x.rpartition("/")[0] == cwd):
                                name = f.rpartition("/")[2]
                                data.sendall(f"drwxrwxrwx   1 user     ftp            0 Jan 01 1980 {name}\r\n".encode())
                            for f, d in self.files.items():
                                if f.rpartition("/")[0] == cwd:
                                    name = f.rpartition("/")[2]
                                    data.sendall(f"-rw-rw-rw-   1 user     ftp  {len(d):11d} Dec 01 12:00 {name}\r\n".encode())
                        else:
                            data.sendall(self.files[f"{cwd}/{arg}"])
                    passive.close()
                    say("226 done")
                elif cmd == "DELE":
                    self.files.pop(f"{cwd}/{arg}", None)
                    say("250 gone")
                elif cmd == "QUIT":
                    say("221 bye")
                    return
                else:
                    say("502 no")
