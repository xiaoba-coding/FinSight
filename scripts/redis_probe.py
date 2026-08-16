"""Redis 认证探测脚本（开发用）：探测本机 Redis 是否需要密码及常见密码。"""
import socket


def send_cmd(sock, *parts):
    """构造 RESP 数组命令并发送，返回响应。"""
    cmd = b"*%d\r\n" % len(parts)
    for p in parts:
        cmd += b"$%d\r\n%s\r\n" % (len(p), p)
    sock.sendall(cmd)
    return sock.recv(4096)


def main():
    s = socket.create_connection(("127.0.0.1", 6379), timeout=3)
    # 1) 无密码 PING
    resp = send_cmd(s, b"PING")
    print("PING(no auth):", resp[:80])
    # 2) 尝试常见密码
    for pw in [b"123456", b"redis", b"root", b"password", b"admin", b"finsight", b"12345678"]:
        resp = send_cmd(s, b"AUTH", pw)
        print("AUTH", pw.decode(), "->", resp[:80])
        if resp.startswith(b"+OK"):
            print(">>> 密码是:", pw.decode())
            break
    s.close()


if __name__ == "__main__":
    main()
