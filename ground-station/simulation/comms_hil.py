"""
comms_hil.py
Integración del enlace RF con el HIL simulator.

Incluye:
  - Simulación de delay (1-3 segundos para LEO)
  - Logger de comunicaciones
  - Integración con el simulador HIL existente
"""

import time
import json
import queue
import logging
from dataclasses import dataclass, field
from datetime import datetime, UTC
from typing import Optional, Callable
from threading import Thread, Lock

try:
    from ground_station import (
        GroundStation,
        SatelliteConfig,
        RFLink,
        GroundStationConfig,
        RFLinkConfig,
    )
    from rf_simulator import RFSimulator, Packet
except ImportError:
    from simulation.ground_station import (
        GroundStation,
        SatelliteConfig,
        RFLink,
        GroundStationConfig,
        RFLinkConfig,
    )
    from simulation.rf_simulator import RFSimulator, Packet


@dataclass
class CommsLog:
    """Registro de comunicación."""

    timestamp: datetime
    direction: str  # "tx" o "rx"
    frequency: float
    snr: float
    ber: float
    payload_size: int
    success: bool
    delay_ms: float
    doppler_hz: float


@dataclass
class CommsConfig:
    """Configuración de comunicaciones."""

    enable_logging: bool = True
    log_file: str = "comms_log.jsonl"
    propagation_delay_ms: float = 2000.0  # 2 segundos típ.
    jitter_ms: float = 500.0
    enable_doppler: bool = True
    enable_errors: bool = True


class CommsLogger:
    """Logger de comunicaciones."""

    def __init__(self, log_file: str = "comms_log.jsonl"):
        self.log_file = log_file
        self.entries: list[CommsLog] = []
        self.lock = Lock()

    def log(self, entry: CommsLog):
        """Registra una comunicación."""
        with self.lock:
            self.entries.append(entry)
            if self.log_file:
                with open(self.log_file, "a") as f:
                    f.write(
                        json.dumps(
                            {
                                "timestamp": entry.timestamp.isoformat(),
                                "direction": entry.direction,
                                "frequency": entry.frequency,
                                "snr": entry.snr,
                                "ber": entry.ber,
                                "payload_size": entry.payload_size,
                                "success": entry.success,
                                "delay_ms": entry.delay_ms,
                                "doppler_hz": entry.doppler_hz,
                            }
                        )
                        + "\n"
                    )

    def get_stats(self) -> dict:
        """Retorna estadísticas."""
        with self.lock:
            total = len(self.entries)
            if total == 0:
                return {"total": 0, "success_rate": 0.0}
            success = sum(1 for e in self.entries if e.success)
            return {
                "total": total,
                "success": success,
                "success_rate": success / total,
                "avg_snr": sum(e.snr for e in self.entries) / total,
            }


class CommsHIL:
    """Integración RF link con HIL."""

    def __init__(
        self,
        gs_config: GroundStationConfig,
        sat_config: SatelliteConfig,
        link_config: RFLinkConfig,
        comms_config: Optional[CommsConfig] = None,
    ):
        self.gs = GroundStation(gs_config)
        self.sat = sat_config
        self.link = RFLink(self.gs, sat_config, link_config)
        self.config = comms_config or CommsConfig()
        self.logger = CommsLogger(self.config.log_file) if self.config.enable_logging else None
        self.rf_sim = RFSimulator(
            transmit_power_w=sat_config.transmit_power,
            frequency_hz=link_config.frequency,
        )

        self.tx_queue: queue.Queue[bytes] = queue.Queue()
        self.rx_queue: queue.Queue[bytes] = queue.Queue()
        self.running = False
        self.thread: Optional[Thread] = None

        self._elevation = 45.0

    def set_elevation(self, elevation_deg: float):
        """Actualiza elevación actual."""
        self._elevation = elevation_deg

    def start(self):
        """Inicia el hilo de comunicaciones."""
        self.running = True
        self.thread = Thread(target=self._process_loop, daemon=True)
        self.thread.start()

    def stop(self):
        """Detiene el hilo de comunicaciones."""
        self.running = False
        if self.thread:
            self.thread.join(timeout=2.0)

    def send(self, payload: bytes) -> bool:
        """Envía payload al satélite."""
        self.tx_queue.put(payload)
        return True

    def receive(self, timeout: float = 1.0) -> Optional[bytes]:
        """Recibe payload del satélite."""
        try:
            return self.rx_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def _process_loop(self):
        """Procesa mensajes en cola."""
        while self.running:
            try:
                payload = self.tx_queue.get(timeout=0.1)
                self._process_tx(payload)
            except queue.Empty:
                pass

    def _process_tx(self, payload: bytes):
        """Procesa transmisión."""
        timestamp = datetime.now(UTC)

        snr_db = self.link.snr(self._elevation)
        ber = self.link.ber(snr_db, self.link.link.data_rate)
        doppler = self.link.doppler_shift(self._elevation, 7500.0)

        delay = self.config.propagation_delay_ms / 1000.0
        if self.config.jitter_ms > 0:
            import random

            delay += random.uniform(-1, 1) * self.config.jitter_ms / 1000.0
        time.sleep(delay)

        frame = self.rf_sim.send(payload)

        if self.config.enable_errors:
            result = self.rf_sim.receive(frame, snr_db)
            success = result is not None
        else:
            success = True

        if self.logger:
            self.logger.log(
                CommsLog(
                    timestamp=timestamp,
                    direction="tx",
                    frequency=self.link.link.frequency,
                    snr=snr_db,
                    ber=ber,
                    payload_size=len(payload),
                    success=success,
                    delay_ms=delay * 1000,
                    doppler_hz=doppler,
                )
            )

        if success:
            self.rx_queue.put(payload)

    def get_link_status(self) -> dict:
        """Retorna estado del enlace."""
        snr = self.link.snr(self._elevation)
        rx_power = self.link.received_power(self._elevation)
        path_loss = self.link.path_loss_friis(
            self.link.calculate_distance(self._elevation, self.sat.altitude * 1000)
        )
        return {
            "elevation_deg": self._elevation,
            "snr_db": snr,
            "rx_power_dbw": rx_power,
            "path_loss_db": path_loss,
            "distance_km": self.link.calculate_distance(self._elevation, self.sat.altitude * 1000)
            / 1000,
        }
