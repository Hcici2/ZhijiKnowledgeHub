import socket,struct,threading

GROUP="239.255.83.17"
PORT=38464
QUERY=b"ZH-DISCOVER-1"

def advertise(service):
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM,socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        sock.bind(("",PORT))
        sock.setsockopt(socket.IPPROTO_IP,socket.IP_ADD_MEMBERSHIP,socket.inet_aton(GROUP)+socket.inet_aton(service.address))
        sock.settimeout(0.5)
    except OSError:
        sock.close();return None
    def loop():
        while sock.fileno()>=0:
            try:
                data,peer=sock.recvfrom(64)
                if data==QUERY:
                    # Include library UUID and CA fingerprint prefix so paired devices can rediscover after IP/port changes.
                    # Full TLS CA chain + Bearer token verification is still required before trusting the endpoint.
                    reply=f"ZH1 {service.port} {service.library} {service.pin[:16]}"
                    sock.sendto(reply.encode("ascii"),peer)
            except socket.timeout:continue
            except OSError:break
    threading.Thread(target=loop,daemon=True).start();return sock
