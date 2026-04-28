"""
TCP Message Broker for CubeSat HIL microservices architecture.
Handles component registration, topic subscriptions, and message routing.
"""

import json
import socket
import threading
import logging
import signal
import sys
import os
from datetime import datetime
from typing import Dict, Set, Optional, Any
from dataclasses import dataclass, asdict

# Fix imports for direct execution
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import (
    BrokerConfig,
    Topics,
    MessageType,
    NetworkConstants,
    PROTOCOL_VERSION,
    MESSAGE_DELIMITER,
    MAX_MESSAGE_SIZE,
)


@dataclass
class ClientInfo:
    """Information about a connected client."""
    client_id: str
    socket: socket.socket
    address: tuple
    subscribed_topics: Set[str]
    registered_at: datetime
    last_heartbeat: datetime
    is_component: bool = True


class CommsBroker:
    """
    TCP-based message broker for inter-component communication.
    Supports topic-based message routing with pub/sub pattern.
    """
    
    def __init__(self, config: Optional[BrokerConfig] = None):
        self.config = config or BrokerConfig()
        self.logger = logging.getLogger("comms_broker")
        
        self._clients: Dict[str, ClientInfo] = {}
        self._topics: Dict[str, Set[str]] = {topic.value: set() for topic in Topics}
        self._lock = threading.RLock()
        
        self._server_socket: Optional[socket.socket] = None
        self._running = False
        self._client_id_counter = 0
        
        self._setup_signal_handlers()
    
    def _setup_signal_handlers(self) -> None:
        """Setup graceful shutdown handlers."""
        signal.signal(signal.SIGINT, self._signal_handler)
        signal.signal(signal.SIGTERM, self._signal_handler)
    
    def _signal_handler(self, signum: int, frame: Any) -> None:
        """Handle shutdown signals."""
        self.logger.info("Interrupt received, shutting down gracefully...")
        self._running = False
    
    def run(self) -> None:
        """Entry point for the launcher."""
        self.start()
    
    def start(self) -> None:
        """Start the message broker server."""
        self._server_socket = socket.socket(
            socket.AF_INET,
            socket.SOCK_STREAM
        )
        
        if NetworkConstants.SO_REUSEADDR:
            self._server_socket.setsockopt(
                socket.SOL_SOCKET,
                socket.SO_REUSEADDR,
                1
            )
        
        if NetworkConstants.TCP_NODELAY:
            self._server_socket.setsockopt(
                socket.IPPROTO_TCP,
                socket.TCP_NODELAY,
                1
            )
        
        self._server_socket.bind(
            (self.config.host, self.config.port)
        )
        self._server_socket.listen(self.config.max_connections)
        self._server_socket.settimeout(1.0)
        
        self._running = True
        
        self.logger.info(
            f"Comms Broker started on {self.config.host}:{self.config.port}"
        )
        self.logger.info(f"Available topics: {[t.value for t in Topics]}")
        
        accept_thread = threading.Thread(
            target=self._accept_connections,
            daemon=True
        )
        accept_thread.start()
        
        heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            daemon=True
        )
        heartbeat_thread.start()
        
        import time
        try:
            while self._running:
                time.sleep(0.5)
        except KeyboardInterrupt:
            self.stop()
    
    def stop(self) -> None:
        """Stop the message broker and close all connections."""
        self._running = False
        
        with self._lock:
            for client_id in list(self._clients.keys()):
                self._disconnect_client(client_id)
        
        if self._server_socket:
            try:
                self._server_socket.close()
            except Exception:
                pass
        
        self.logger.info("Comms Broker stopped")
    
    def _accept_connections(self) -> None:
        """Accept incoming client connections."""
        while self._running:
            try:
                client_socket, address = self._server_socket.accept()
                client_socket.settimeout(self.config.socket_timeout)
                
                # Enable TCP keepalive if configured
                if NetworkConstants.SO_KEEPALIVE:
                    client_socket.setsockopt(
                        socket.SOL_SOCKET,
                        socket.SO_KEEPALIVE,
                        1
                    )
                
                self._client_id_counter += 1
                client_id = f"client_{self._client_id_counter}"
                
                client_info = ClientInfo(
                    client_id=client_id,
                    socket=client_socket,
                    address=address,
                    subscribed_topics=set(),
                    registered_at=datetime.now(),
                    last_heartbeat=datetime.now(),
                )
                
                with self._lock:
                    self._clients[client_id] = client_info
                
                self.logger.info(f"New connection from {address} ({client_id})")
                
                thread = threading.Thread(
                    target=self._handle_client,
                    args=(client_id,),
                    daemon=True
                )
                thread.start()
                
            except socket.timeout:
                continue
            except Exception as e:
                if self._running:
                    self.logger.error(f"Error accepting connection: {e}")
    
    def _handle_client(self, client_id: str) -> None:
        """Handle messages from a connected client."""
        buffer = b""
        
        while self._running:
            try:
                data = self._clients[client_id].socket.recv(
                    self.config.recv_buffer_size
                )
                
                if not data:
                    break
                
                buffer += data
                
                while MESSAGE_DELIMITER in buffer:
                    message, buffer = buffer.split(
                        MESSAGE_DELIMITER, 1
                    )
                    self._process_message(client_id, message)
                
                if len(buffer) > MAX_MESSAGE_SIZE:
                    self.logger.warning(
                        f"Buffer overflow for {client_id}, resetting"
                    )
                    break
                    
            except socket.timeout:
                continue
            except Exception as e:
                self.logger.debug(f"Client {client_id} disconnected: {e}")
                break
        
        self._disconnect_client(client_id)
    
    def _process_message(self, client_id: str, raw_message: bytes) -> None:
        """Process a received message and route appropriately."""
        try:
            message = json.loads(raw_message.decode("utf-8"))
            msg_type = message.get("type")
            topic = message.get("topic", "")
            
            with self._lock:
                # Update last_heartbeat on ANY message - if client is communicating, it's alive
                if client_id not in self._clients:
                    return
                self._clients[client_id].last_heartbeat = datetime.now()
                
                if msg_type == MessageType.REGISTER.value:
                    self._handle_register(client_id, message)
                elif msg_type == MessageType.DEREGISTER.value:
                    self._handle_deregister(client_id)
                elif msg_type == MessageType.SUBSCRIBE.value:
                    self._handle_subscribe(client_id, topic)
                elif msg_type == MessageType.UNSUBSCRIBE.value:
                    self._handle_unsubscribe(client_id, topic)
                elif msg_type == MessageType.PUBLISH.value:
                    self._handle_publish(client_id, topic, message)
                elif msg_type == MessageType.HEARTBEAT.value:
                    self._handle_heartbeat(client_id)
                else:
                    self.logger.warning(
                        f"Unknown message type: {msg_type} from {client_id}"
                    )
                    
        except json.JSONDecodeError as e:
            self.logger.error(f"Invalid JSON from {client_id}: {e}")
        except Exception as e:
            self.logger.error(f"Error processing message: {e}")
    
    def _handle_register(self, client_id: str, message: dict) -> None:
        """Handle component registration."""
        if client_id in self._clients:
            self._clients[client_id].is_component = True
            self.logger.info(
                f"Component registered: {client_id} - "
                f"{message.get('component_type', 'unknown')}"
            )
            
            self._send_ack(client_id, "registered")
            
            self._broadcast_system_message(
                "system",
                f"Component {client_id} joined"
            )
    
    def _handle_deregister(self, client_id: str) -> None:
        """Handle component deregistration."""
        self.logger.info(f"Component deregistered: {client_id}")
        self._broadcast_system_message(
            "system",
            f"Component {client_id} left"
        )
        self._disconnect_client(client_id)
    
    def _handle_subscribe(self, client_id: str, topic: str) -> None:
        """Handle topic subscription request."""
        if client_id not in self._clients:
            return
        
        if topic not in self._topics:
            self.logger.warning(f"Unknown topic subscription: {topic}")
            self._send_nack(client_id, f"Unknown topic: {topic}")
            return
        
        with self._lock:
            self._clients[client_id].subscribed_topics.add(topic)
            self._topics[topic].add(client_id)
        
        self.logger.debug(
            f"{client_id} subscribed to {topic}"
        )
        self._send_ack(client_id, f"subscribed:{topic}")
    
    def _handle_unsubscribe(self, client_id: str, topic: str) -> None:
        """Handle topic unsubscription request."""
        if client_id not in self._clients:
            return
        
        with self._lock:
            self._clients[client_id].subscribed_topics.discard(topic)
            self._topics[topic].discard(client_id)
        
        self.logger.debug(f"{client_id} unsubscribed from {topic}")
        self._send_ack(client_id, f"unsubscribed:{topic}")
    
    def _handle_publish(self, client_id: str, topic: str, message: dict) -> None:
        """Handle message publishing to a topic."""
        if topic not in self._topics:
            self.logger.warning(f"Publish to unknown topic: {topic}")
            return
        
        message["sender"] = client_id
        message["timestamp"] = datetime.now().isoformat()
        
        with self._lock:
            subscribers = list(self._topics[topic])
        
        delivered = 0
        for subscriber_id in subscribers:
            if subscriber_id != client_id:
                if self._deliver_message(subscriber_id, message):
                    delivered += 1
        
        self.logger.debug(
            f"Published to {topic}: delivered to {delivered} clients"
        )
    
    def _handle_heartbeat(self, client_id: str) -> None:
        """Handle heartbeat from a client."""
        if client_id in self._clients:
            self._clients[client_id].last_heartbeat = datetime.now()
    
    def _deliver_message(self, client_id: str, message: dict) -> bool:
        """Deliver a message to a specific client."""
        if client_id not in self._clients:
            return False
        
        try:
            raw_message = (
                json.dumps(message, default=str).encode("utf-8")
                + MESSAGE_DELIMITER
            )
            self._clients[client_id].socket.sendall(raw_message)
            return True
        except Exception as e:
            self.logger.warning(
                f"Failed to deliver message to {client_id}: {e}"
            )
            return False
    
    def _broadcast_system_message(self, topic: str, content: str) -> None:
        """Broadcast a system message to all clients."""
        message = {
            "type": "system",
            "topic": topic,
            "content": content,
            "timestamp": datetime.now().isoformat(),
        }
        
        with self._lock:
            clients = list(self._clients.keys())
        
        for client_id in clients:
            self._deliver_message(client_id, message)
    
    def _send_ack(self, client_id: str, message: str) -> None:
        """Send acknowledgment to a client."""
        ack = {
            "type": MessageType.ACK.value,
            "message": message,
            "timestamp": datetime.now().isoformat(),
        }
        self._deliver_message(client_id, ack)
    
    def _send_nack(self, client_id: str, error: str) -> None:
        """Send negative acknowledgment to a client."""
        nack = {
            "type": MessageType.NACK.value,
            "error": error,
            "timestamp": datetime.now().isoformat(),
        }
        self._deliver_message(client_id, nack)
    
    def _disconnect_client(self, client_id: str) -> None:
        """Disconnect and cleanup a client."""
        with self._lock:
            if client_id not in self._clients:
                return
            
            client = self._clients[client_id]
            
            for topic in client.subscribed_topics:
                self._topics[topic].discard(client_id)
            
            try:
                client.socket.close()
            except Exception:
                pass
            
            del self._clients[client_id]
        
        self.logger.info(f"Disconnected {client_id}")
    
    def _heartbeat_loop(self) -> None:
        """Send periodic heartbeat checks to all clients."""
        while self._running:
            try:
                with self._lock:
                    clients = list(self._clients.keys())
                
                for client_id in clients:
                    heartbeat = {
                        "type": MessageType.HEARTBEAT.value,
                        "timestamp": datetime.now().isoformat(),
                    }
                    self._deliver_message(client_id, heartbeat)
                
                self._cleanup_stale_connections()
                
            except Exception as e:
                self.logger.error(f"Error in heartbeat loop: {e}")
            
            threading.Event().wait(self.config.heartbeat_interval)
    
    def _cleanup_stale_connections(self) -> None:
        """Remove clients that haven't sent heartbeats."""
        cutoff = datetime.now()
        
        with self._lock:
            stale = [
                cid for cid, info in self._clients.items()
                if (cutoff - info.last_heartbeat).total_seconds()
                > self.config.topic_ttl
            ]
        
        for client_id in stale:
            self.logger.warning(
                f"Removing stale connection: {client_id}"
            )
            self._disconnect_client(client_id)
    
    def get_stats(self) -> dict:
        """Get broker statistics."""
        with self._lock:
            return {
                "connected_clients": len(self._clients),
                "topics": {
                    topic: len(subscribers)
                    for topic, subscribers in self._topics.items()
                },
                "total_subscriptions": sum(
                    len(s) for s in self._topics.values()
                ),
            }


def main():
    """Main entry point for running the broker directly."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    
    broker = CommsBroker()
    try:
        broker.start()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
