
import tkinter as tk
from tkinter import messagebox
from datetime import datetime
from collections import deque
import csv
import os
import time

import serial
import serial.tools.list_ports

from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg


# =========================================================
# CONFIGURATION
# =========================================================

BAUD_RATE = 9600

DRY_LIMIT = 30
WET_TARGET = 60
MAX_POINTS = 90
WATERING_LIMIT = 15  # seconds
LOG_FILE = "plant_health_log.csv"

BG = "#F3F6F0"
CARD = "#FFFFFF"
GREEN = "#237A57"
DARK_GREEN = "#174B38"
LIGHT_GREEN = "#E4F3E9"
TEXT = "#20352A"
MUTED = "#718078"
ORANGE = "#D97732"
LIGHT_ORANGE = "#FFF0DF"
RED = "#C74747"
BORDER = "#E2E9E1"
BLUE = "#4D83BD"

FONT = "Segoe UI"
EMOJI_FONT = "Segoe UI Emoji"


# =========================================================
# MAIN APPLICATION
# =========================================================

class PlantHealthApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Verdant | Plant Health Monitor")
        self.root.geometry("1250x850")
        self.root.minsize(1000, 700)
        self.root.configure(bg=BG)

        self.arduino = None
        self.port = None
        self.last_data_time = None
        self.started_at = time.time()
        self.last_log_time = 0
        self.last_popup_state = None
        self.popup = None
        self.popup_label = None
        self.popup_icon = None
        self.closed = False

        self.times = deque(maxlen=MAX_POINTS)
        self.soil_values = deque(maxlen=MAX_POINTS)
        self.temp_values = deque(maxlen=MAX_POINTS)
        self.humidity_values = deque(maxlen=MAX_POINTS)

        self.soil = None
        self.temp = None
        self.humidity = None
        self.pump = False
        self.score = None
        self.status = "WAITING"
        self.latest_elapsed = 0
        self.watering_started_at = None
        self.watering_remaining = 0
        self.watering_cycle_expired = False

        self.setup_log()
        self.build_ui()
        self.connect_arduino()

        self.root.protocol("WM_DELETE_WINDOW", self.close_app)
        self.root.after(100, self.poll_serial)
        self.root.after(1000, self.refresh_ui)
        self.root.after(1500, self.update_graphs)

    # -----------------------------------------------------
    # CSV LOG
    # -----------------------------------------------------

    def setup_log(self):
        new_file = (
            not os.path.exists(LOG_FILE)
            or os.path.getsize(LOG_FILE) == 0
        )

        self.log_file = open(
            LOG_FILE, "a", newline="", encoding="utf-8"
        )
        self.writer = csv.writer(self.log_file)

        if new_file:
            self.writer.writerow([
                "Date_Time", "Elapsed_Seconds",
                "Soil_Moisture_Percent", "Temperature_C",
                "Air_Humidity_Percent", "Pump",
                "Environment_Score", "Status"
            ])
            self.log_file.flush()

    # -----------------------------------------------------
    # UI HELPERS
    # -----------------------------------------------------

    def make_label(self, parent, text, size=10,
                   color=TEXT, bold=False, **kwargs):
        return tk.Label(
            parent,
            text=text,
            font=(FONT, size, "bold" if bold else "normal"),
            bg=kwargs.pop("bg", CARD),
            fg=color,
            **kwargs
        )

    def card(self, parent, **kwargs):
        return tk.Frame(
            parent,
            bg=CARD,
            highlightbackground=BORDER,
            highlightthickness=1,
            **kwargs
        )

    def build_ui(self):
        # Header
        header = tk.Frame(self.root, bg=DARK_GREEN, height=90)
        header.pack(fill="x")
        header.pack_propagate(False)

        brand = tk.Frame(header, bg=DARK_GREEN)
        brand.pack(side="left", padx=26, pady=15)

        tk.Label(
            brand, text="❋  VERDANT",
            font=(FONT, 20, "bold"),
            bg=DARK_GREEN, fg="white"
        ).pack(anchor="w")

        tk.Label(
            brand, text="SMART PLANT CARE SYSTEM",
            font=(FONT, 9),
            bg=DARK_GREEN, fg="#C7E4D1"
        ).pack(anchor="w")

        connection = tk.Frame(header, bg=DARK_GREEN)
        connection.pack(side="right", padx=26)

        self.connection_dot = tk.Label(
            connection, text="●",
            font=(FONT, 12), bg=DARK_GREEN, fg="#F5C46A"
        )
        self.connection_dot.pack(side="left", padx=5)

        self.connection_label = tk.Label(
            connection, text="Searching for Arduino...",
            font=(FONT, 10, "bold"),
            bg=DARK_GREEN, fg="white"
        )
        self.connection_label.pack(side="left")

        # Main scroll-free content
        content = tk.Frame(self.root, bg=BG)
        content.pack(fill="both", expand=True, padx=24, pady=18)

        title_row = tk.Frame(content, bg=BG)
        title_row.pack(fill="x", pady=(0, 14))

        left = tk.Frame(title_row, bg=BG)
        left.pack(side="left")

        self.make_label(
            left, "Plant Health Monitor", 21, DARK_GREEN, True,
            bg=BG
        ).pack(anchor="w")

        self.make_label(
            left, "Real-time environment and irrigation dashboard",
            10, MUTED, bg=BG
        ).pack(anchor="w", pady=(3, 0))

        self.clock_label = self.make_label(
            title_row, "", 10, MUTED, bg=BG
        )
        self.clock_label.pack(side="right", anchor="center")

        # Persistent status banner
        self.banner = tk.Frame(content, bg=LIGHT_GREEN)
        self.banner.pack(fill="x", pady=(0, 16))

        self.banner_icon = tk.Label(
            self.banner, text="🌱", font=(EMOJI_FONT, 19),
            bg=LIGHT_GREEN, fg=GREEN
        )
        self.banner_icon.pack(side="left", padx=(15, 10), pady=12)

        banner_text = tk.Frame(self.banner, bg=LIGHT_GREEN)
        banner_text.pack(side="left", fill="x", expand=True, pady=10)

        self.banner_title = tk.Label(
            banner_text, text="Waiting for sensor readings",
            font=(FONT, 11, "bold"), bg=LIGHT_GREEN, fg=DARK_GREEN
        )
        self.banner_title.pack(anchor="w")

        self.banner_subtitle = tk.Label(
            banner_text, text="Connect your Arduino to begin monitoring.",
            font=(FONT, 9), bg=LIGHT_GREEN, fg=MUTED
        )
        self.banner_subtitle.pack(anchor="w", pady=(3, 0))

        # Metric cards
        metrics = tk.Frame(content, bg=BG)
        metrics.pack(fill="x", pady=(0, 16))

        for i in range(4):
            metrics.grid_columnconfigure(i, weight=1, uniform="metric")

        self.soil_value = self.metric_card(
            metrics, 0, "💧", "SOIL MOISTURE", "--", "%", BLUE
        )
        self.temp_value = self.metric_card(
            metrics, 1, "🌡", "TEMPERATURE", "--", "°C", ORANGE
        )
        self.humidity_value = self.metric_card(
            metrics, 2, "☁", "AIR HUMIDITY", "--", "%", BLUE
        )
        self.health_value = self.metric_card(
            metrics, 3, "🌿", "ENVIRONMENT SCORE", "--", "/100", GREEN
        )

        # Graph section
        graph_card = self.card(content)
        graph_card.pack(fill="both", expand=True, pady=(0, 14))

        graph_header = tk.Frame(graph_card, bg=CARD)
        graph_header.pack(fill="x", padx=16, pady=(12, 0))

        self.make_label(
            graph_header, "Live Sensor Trends", 12, DARK_GREEN, True
        ).pack(side="left")

        self.make_label(
            graph_header, "Last 90 readings", 9, MUTED
        ).pack(side="right")

        self.figure = Figure(figsize=(9, 3.4), dpi=100, facecolor=CARD)
        self.ax_soil = self.figure.add_subplot(311)
        self.ax_temp = self.figure.add_subplot(312)
        self.ax_hum = self.figure.add_subplot(313)

        self.figure.subplots_adjust(
            left=0.10, right=0.97, top=0.95,
            bottom=0.10, hspace=0.9
        )

        for ax in (self.ax_soil, self.ax_temp, self.ax_hum):
            ax.set_facecolor(CARD)
            ax.grid(True, alpha=0.18)
            ax.tick_params(labelsize=8, colors=MUTED)
            for spine in ax.spines.values():
                spine.set_color(BORDER)

        self.ax_soil.set_title("Soil moisture (%)", fontsize=9, loc="left")
        self.ax_soil.set_ylim(0, 100)
        self.ax_soil.axhline(
            DRY_LIMIT, linestyle="--", color=ORANGE,
            linewidth=1, label="Dry threshold"
        )
        self.ax_soil.axhline(
            WET_TARGET, linestyle="--", color=GREEN,
            linewidth=1, label="Wet target"
        )
        self.ax_soil.legend(loc="upper left", fontsize=7, ncol=2)

        self.ax_temp.set_title(
            "Temperature (°C)", fontsize=9, loc="left"
        )
        self.ax_hum.set_title(
            "Air humidity (%)", fontsize=9, loc="left"
        )
        self.ax_hum.set_ylim(0, 100)
        self.ax_hum.set_xlabel("Elapsed time (seconds)", fontsize=8)

        self.soil_line, = self.ax_soil.plot(
            [], [], color=BLUE, linewidth=2
        )
        self.temp_line, = self.ax_temp.plot(
            [], [], color=ORANGE, linewidth=2
        )
        self.hum_line, = self.ax_hum.plot(
            [], [], color=GREEN, linewidth=2
        )

        self.canvas = FigureCanvasTkAgg(
            self.figure, master=graph_card
        )
        self.canvas.get_tk_widget().pack(
            fill="both", expand=True, padx=10, pady=(0, 8)
        )

        # Footer / pump status
        footer = self.card(content)
        footer.pack(fill="x")

        self.pump_label = self.make_label(
            footer, "⚙  Pump: WAITING", 10, MUTED, True
        )
        self.pump_label.pack(side="left", padx=16, pady=12)

        self.timer_label = self.make_label(
            footer, "⏱  Watering timer: READY", 10, MUTED, True
        )
        self.timer_label.pack(side="left", padx=16, pady=12)

        self.last_water_label = self.make_label(
            footer, "Last update: --", 9, MUTED
        )
        self.last_water_label.pack(side="right", padx=16, pady=12)

    def metric_card(self, parent, column, icon, title,
                    initial, unit, color):
        box = self.card(parent)
        box.grid(
            row=0, column=column, sticky="nsew",
            padx=(0 if column == 0 else 5,
                  0 if column == 3 else 5)
        )

        tk.Label(
            box, text=icon, font=(EMOJI_FONT, 18),
            bg=CARD, fg=color
        ).pack(anchor="w", padx=13, pady=(11, 3))

        self.make_label(
            box, title, 8, MUTED, True
        ).pack(anchor="w", padx=13)

        value_label = self.make_label(
            box, f"{initial} {unit}", 20, DARK_GREEN, True
        )
        value_label.pack(anchor="w", padx=13, pady=(5, 12))

        return value_label

    # -----------------------------------------------------
    # SERIAL CONNECTION
    # -----------------------------------------------------

    def find_arduino_connection(self):
        """
        Search available serial ports and identify the Arduino by its
        expected DATA message. This avoids relying on a fixed COM number.
        """
        for port_info in serial.tools.list_ports.comports():
            candidate = port_info.device
            test_connection = None

            try:
                test_connection = serial.Serial(
                    candidate, BAUD_RATE, timeout=0.35
                )

                # Opening an Arduino serial port may reset the board.
                time.sleep(2.2)
                test_connection.reset_input_buffer()

                # Accept a port only when it sends the expected project data.
                deadline = time.time() + 2.0
                while time.time() < deadline:
                    line = test_connection.readline().decode(
                        "utf-8", errors="ignore"
                    ).strip()

                    parts = line.split(",")
                    if len(parts) == 8 and parts[0] == "DATA":
                        return candidate, test_connection

            except (serial.SerialException, OSError):
                pass

            if test_connection is not None:
                try:
                    test_connection.close()
                except Exception:
                    pass

        return None, None

    def connect_arduino(self):
        try:
            if self.arduino and self.arduino.is_open:
                self.arduino.close()

            self.arduino = None
            self.port = None
            self.connection_label.config(text="Searching for Arduino...")
            self.connection_dot.config(fg="#F5C46A")

            detected_port, connection = self.find_arduino_connection()

            if connection is None:
                self.connection_label.config(text="Arduino not found")
                self.connection_dot.config(fg="#FF8585")
                self.set_banner(
                    "Arduino not detected",
                    "Connect the Arduino and check its USB cable and driver.",
                    "⚠", LIGHT_ORANGE, ORANGE
                )
                return

            self.port = detected_port
            self.arduino = connection
            self.arduino.reset_input_buffer()

            self.connection_label.config(
                text=f"Connected · {self.port}"
            )
            self.connection_dot.config(fg="#69DB94")

        except (serial.SerialException, OSError) as exc:
            self.arduino = None
            self.port = None
            self.connection_label.config(text="Arduino connection failed")
            self.connection_dot.config(fg="#FF8585")
            self.set_banner(
                "Arduino connection failed",
                "Check the USB connection and close Arduino Serial Monitor.",
                "⚠", LIGHT_ORANGE, ORANGE
            )
            print("Serial connection error:", exc)

    def poll_serial(self):
        if self.closed:
            return

        if self.arduino is None or not self.arduino.is_open:
            self.connect_arduino()
            self.root.after(2000, self.poll_serial)
            return

        try:
            # Process available lines without blocking the GUI
            count = 0
            while self.arduino.in_waiting and count < 30:
                line = self.arduino.readline().decode(
                    "utf-8", errors="ignore"
                ).strip()
                count += 1

                parts = line.split(",")

                if len(parts) != 8 or parts[0] != "DATA":
                    continue

                try:
                    elapsed = int(parts[1]) / 1000.0
                    soil = int(parts[2])
                    temp = float(parts[3])
                    humidity = float(parts[4])
                    pump = bool(int(parts[5]))
                    score = int(parts[6])
                    status = parts[7]

                    if not 0 <= soil <= 100:
                        continue

                    self.soil = soil
                    self.temp = temp if temp >= 0 else None
                    self.humidity = (
                        humidity if humidity >= 0 else None
                    )
                    previous_pump = self.pump
                    self.pump = pump

                    if self.pump and not previous_pump:
                        self.watering_started_at = time.time()
                        self.watering_cycle_expired = False
                        self.watering_remaining = WATERING_LIMIT
                    elif not self.pump and previous_pump:
                        self.watering_started_at = None
                        self.watering_remaining = 0
                        self.watering_cycle_expired = False

                    self.score = score
                    self.status = status
                    self.latest_elapsed = elapsed
                    self.last_data_time = time.time()

                    self.times.append(elapsed)
                    self.soil_values.append(soil)
                    self.temp_values.append(
                        self.temp if self.temp is not None else float("nan")
                    )
                    self.humidity_values.append(
                        self.humidity if self.humidity is not None
                        else float("nan")
                    )

                    # Log no faster than once every 1.5 seconds
                    if time.time() - self.last_log_time >= 1.5:
                        self.writer.writerow([
                            datetime.now().isoformat(timespec="seconds"),
                            round(elapsed, 2),
                            soil,
                            self.temp if self.temp is not None else "",
                            self.humidity if self.humidity is not None else "",
                            "ON" if pump else "OFF",
                            score,
                            status
                        ])
                        self.log_file.flush()
                        self.last_log_time = time.time()

                except (ValueError, IndexError):
                    continue

        except (serial.SerialException, OSError) as exc:
            print("Serial read error:", exc)
            try:
                self.arduino.close()
            except Exception:
                pass
            self.arduino = None

        self.root.after(100, self.poll_serial)

    # -----------------------------------------------------
    # STATUS BANNER AND PERSISTENT POPUP
    # -----------------------------------------------------

    def set_banner(self, title, subtitle, icon, bg, fg):
        self.banner.configure(bg=bg)
        self.banner_icon.configure(text=icon, bg=bg, fg=fg)
        self.banner_title.configure(text=title, bg=bg, fg=fg)
        self.banner_subtitle.configure(
            text=subtitle, bg=bg, fg=fg
        )

        for child in self.banner.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=bg)
                for item in child.winfo_children():
                    item.configure(bg=bg)

    def show_persistent_popup(self, title, subtitle, wet=False):
        # Keep one popup window and update its content
        if self.popup is None or not self.popup.winfo_exists():
            self.popup = tk.Toplevel(self.root)
            self.popup.title("Plant Care Alert")
            self.popup.geometry("370x145")
            self.popup.resizable(False, False)
            self.popup.configure(bg=CARD)
            self.popup.attributes("-topmost", True)

            self.popup.protocol(
                "WM_DELETE_WINDOW",
                lambda: None  # stays until soil is wet
            )

            top = tk.Frame(self.popup, bg=LIGHT_ORANGE)
            top.pack(fill="x")

            self.popup_icon = tk.Label(
                top, text="💧", font=(EMOJI_FONT, 22),
                bg=LIGHT_ORANGE, fg=ORANGE
            )
            self.popup_icon.pack(side="left", padx=14, pady=12)

            text_frame = tk.Frame(top, bg=LIGHT_ORANGE)
            text_frame.pack(side="left", fill="x", expand=True, pady=12)

            self.popup_label = tk.Label(
                text_frame, text=title,
                font=(FONT, 12, "bold"),
                bg=LIGHT_ORANGE, fg=DARK_GREEN,
                anchor="w", justify="left"
            )
            self.popup_label.pack(fill="x")

            self.popup_subtitle = tk.Label(
                text_frame, text=subtitle,
                font=(FONT, 9),
                bg=LIGHT_ORANGE, fg=MUTED,
                anchor="w", justify="left",
                wraplength=260
            )
            self.popup_subtitle.pack(fill="x", pady=(5, 0))

            tk.Label(
                self.popup,
                text="This alert will close when the soil is wet.",
                font=(FONT, 8), bg=CARD, fg=MUTED
            ).pack(anchor="w", padx=14, pady=8)

            self.popup.update_idletasks()
            x = self.root.winfo_rootx() + self.root.winfo_width() - 395
            y = self.root.winfo_rooty() + 100
            self.popup.geometry(f"+{max(0, x)}+{max(0, y)}")

        else:
            self.popup_label.config(text=title)
            self.popup_subtitle.config(text=subtitle)

        self.popup_icon.config(text="💧")
        self.popup.lift()

    def close_persistent_popup(self):
        if self.popup is not None:
            try:
                if self.popup.winfo_exists():
                    self.popup.destroy()
            except tk.TclError:
                pass
        self.popup = None
        self.popup_label = None
        self.popup_icon = None

    def moisture_condition(self, soil):
        if soil <= DRY_LIMIT:
            return "BAD", RED
        if soil < WET_TARGET:
            return "AVERAGE", ORANGE
        return "GOOD", GREEN

    def update_watering_timer(self):
        """Update the 15-second display timer.

        The Python GUI can display and track the timer, but it cannot
        physically stop the pump unless the Arduino firmware supports a
        corresponding OFF command.
        """
        if self.watering_started_at is None:
            self.timer_label.config(text="⏱  Watering timer: READY", fg=MUTED)
            return False

        elapsed = time.time() - self.watering_started_at
        remaining = max(0, WATERING_LIMIT - int(elapsed))
        self.watering_remaining = remaining

        if remaining > 0:
            self.timer_label.config(
                text=f"⏱  Watering: {remaining}s remaining", fg=ORANGE
            )
            return True

        self.watering_cycle_expired = True
        self.timer_label.config(
            text="⏱  15s limit reached — pump should stop", fg=RED
        )
        return False

    def refresh_ui(self):
        if self.closed:
            return

        self.clock_label.config(
            text=datetime.now().strftime("%d %b %Y  ·  %I:%M:%S %p")
        )

        if self.last_data_time is None:
            self.root.after(1000, self.refresh_ui)
            return

        # Mark stale readings as disconnected
        if time.time() - self.last_data_time > 5:
            self.connection_label.config(text=f"No data · {self.port or 'USB'}")
            self.connection_dot.config(fg="#FF8585")
            self.set_banner(
                "Sensor data unavailable",
                "Check the Arduino USB connection and serial output.",
                "⚠", LIGHT_ORANGE, ORANGE
            )
            self.root.after(1000, self.refresh_ui)
            return

        self.connection_label.config(text=f"Connected · {self.port or 'USB'}")
        self.connection_dot.config(fg="#69DB94")

        moisture_label, moisture_color = self.moisture_condition(self.soil)
        self.soil_value.config(
            text=moisture_label, fg=moisture_color
        )
        self.temp_value.config(
            text=f"{self.temp:.1f} °C" if self.temp is not None else "-- °C"
        )
        self.humidity_value.config(
            text=f"{self.humidity:.1f} %" if self.humidity is not None else "-- %"
        )
        self.health_value.config(
            text=f"{self.score} /100"
        )

        timer_active = self.update_watering_timer()

        self.pump_label.config(
            text=f"⚙  Pump: {'ON  💧' if self.pump else 'OFF'}",
            fg=ORANGE if self.pump else GREEN
        )
        self.last_water_label.config(
            text="Last update: " + datetime.now().strftime("%I:%M:%S %p")
        )

        # Safety fault takes priority over normal status
        if self.status == "CHECK_WATERING":
            self.set_banner(
                "Watering safety timeout",
                "Pump stopped. Check the tank, tubing and sensor.",
                "⚠", LIGHT_ORANGE, ORANGE
            )
            self.close_persistent_popup()

        elif self.soil >= WET_TARGET and not self.pump:
            self.set_banner(
                "Soil is wet — watering complete!",
                f"Moisture condition: {self.moisture_condition(self.soil)[0]}. The pump is off.",
                "✓", LIGHT_GREEN, GREEN
            )
            # Alert disappears when wet
            self.close_persistent_popup()

        elif self.pump and timer_active:
            remaining = self.watering_remaining
            self.set_banner(
                "Plant is watering",
                f"Moisture: {self.moisture_condition(self.soil)[0]} · {remaining}s remaining",
                "💧", LIGHT_ORANGE, ORANGE
            )
            self.show_persistent_popup(
                "Plant is watering",
                f"Moisture: {self.moisture_condition(self.soil)[0]} · {remaining}s remaining."
            )

        elif self.pump and self.watering_cycle_expired:
            self.set_banner(
                "15-second watering limit reached",
                "The GUI safety timer has expired. The Arduino must stop the pump.",
                "⚠", LIGHT_ORANGE, RED
            )
            self.show_persistent_popup(
                "Watering limit reached",
                "15 seconds have elapsed. Stop the pump before starting another cycle."
            )

        elif self.soil <= DRY_LIMIT:
            self.set_banner(
                "Soil is dry",
                f"Moisture condition: {self.moisture_condition(self.soil)[0]}. Waiting for the pump controller.",
                "⚠", LIGHT_ORANGE, ORANGE
            )
            self.show_persistent_popup(
                "Soil is dry",
                f"Moisture condition: {self.moisture_condition(self.soil)[0]}."
            )

        else:
            self.set_banner(
                "Plant is doing well",
                f"Moisture condition: {self.moisture_condition(self.soil)[0]}. Continuing to monitor.",
                "🌿", LIGHT_GREEN, GREEN
            )
            self.close_persistent_popup()

        self.root.after(1000, self.refresh_ui)

    # -----------------------------------------------------
    # GRAPH UPDATE
    # -----------------------------------------------------

    def update_graphs(self):
        if self.closed:
            return

        if self.times:
            x = list(self.times)

            self.soil_line.set_data(x, list(self.soil_values))
            self.temp_line.set_data(x, list(self.temp_values))
            self.hum_line.set_data(x, list(self.humidity_values))

            right = max(30, x[-1])
            left = max(0, right - 120)

            for ax in (
                self.ax_soil, self.ax_temp, self.ax_hum
            ):
                ax.set_xlim(left, right)

            # Temperature axis adapts to readings
            valid_temps = [
                v for v in self.temp_values
                if v == v  # excludes NaN
            ]
            if valid_temps:
                low = min(valid_temps) - 2
                high = max(valid_temps) + 2
                if high - low < 5:
                    low -= 2
                    high += 2
                self.ax_temp.set_ylim(low, high)

            self.canvas.draw_idle()

        self.root.after(1500, self.update_graphs)

    # -----------------------------------------------------
    # CLEAN EXIT
    # -----------------------------------------------------

    def close_app(self):
        self.closed = True
        self.close_persistent_popup()

        try:
            if self.arduino and self.arduino.is_open:
                self.arduino.close()
        except Exception:
            pass

        try:
            if not self.log_file.closed:
                self.log_file.close()
        except Exception:
            pass

        self.root.destroy()


# =========================================================
# START APP
# =========================================================

if __name__ == "__main__":
    root = tk.Tk()
    app = PlantHealthApp(root)
    root.mainloop()
