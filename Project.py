import pygame
import random
import math
import json
import os

try:
    import serial
    import serial.tools.list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

# Инициализация Pygame
pygame.init()

# Настройки окна
WIDTH, HEIGHT = 1800, 920
screen = pygame.display.set_mode((WIDTH, HEIGHT))
pygame.display.set_caption("Aim Trainer")
clock = pygame.time.Clock()

# Цвета
WHITE = (255, 255, 255)
BLACK = (20, 20, 20)
GRAY = (100, 100, 100)
LIGHT_GRAY = (230, 230, 230)
RED = (220, 50, 50)
GREEN = (50, 180, 50)
BLUE = (50, 120, 220)
ORANGE = (230, 120, 20)
CROSSHAIR_COLOR = (0, 190, 60)

# Шрифты
font_large = pygame.font.SysFont("arial", 54, bold=True)
font_medium = pygame.font.SysFont("arial", 32)
font_small = pygame.font.SysFont("arial", 24)

# Настройки игры и джойстика
TOTAL_WAVES = 15
LEADERBOARD_FILE = "leaderboard.json"
JOYSTICK_SPEED = 22.0      # Максимальная скорость движения прицела (пикселей за кадр)
JOYSTICK_DEADZONE = 35     # Мёртвая зона вокруг центра (от 0 до 512)
INVERT_X = False           # Поменяйте на True, если ось X инвертирована
INVERT_Y = False           # Поменяйте на True, если ось Y инвертирована

DIFFICULTY_SETTINGS = {
    "Лёгкая": {
        "lifetime": 5.0,
        "max_reaction": 0.7,
        "radius": 82,
        "count_range": (1, 1),
        "extra_time_per_target": 0.0,
    },
    "Средняя": {
        "lifetime": 4.0,
        "max_reaction": 0.5,
        "radius": 57,
        "count_range": (1, 1),
        "extra_time_per_target": 0.0,
    },
    "Тяжёлая": {
        "lifetime": 3.0,
        "max_reaction": 0.3,
        "radius": 51,
        "count_range": (1, 3),
        "extra_time_per_target": 0.15,
    },
}
DIFFICULTIES = list(DIFFICULTY_SETTINGS.keys())

class JoystickController:
    def __init__(self, baudrate=115200):
        self.baudrate = baudrate
        self.ser = None
        self.port_name = None
        self.raw_x = 512
        self.raw_y = 512
        self.center_x = 512
        self.center_y = 512
        self.btn_pressed = False
        self.prev_btn = False
        self.last_scan_time = 0.0

    def try_connect(self):
        if not SERIAL_AVAILABLE or self.ser is not None:
            return
        ports = serial.tools.list_ports.comports()
        keywords = ("arduino", "ch340", "cp210", "usb serial", "usb-serial", "acm", "ftdi")
        # Сначала проверяем порты, похожие на Arduino/USB-UART, затем остальные
        sorted_ports = sorted(
            ports,
            key=lambda p: any(k in (p.description or "").lower() for k in keywords),
            reverse=True
        )
        for p in sorted_ports:
            try:
                s = serial.Serial(p.device, self.baudrate, timeout=0)
                self.ser = s
                self.port_name = p.device
                break
            except (serial.SerialException, OSError):
                continue

    def update(self, current_time):
        """Неблокирующее чтение данных. Возвращает True, если в этом кадре нажата кнопка."""
        if not SERIAL_AVAILABLE:
            return False

        if self.ser is None:
            if current_time - self.last_scan_time > 2.0:
                self.last_scan_time = current_time
                self.try_connect()
            return False

        shot_triggered = False
        try:
            while self.ser.in_waiting > 0:
                line = self.ser.readline().decode("utf-8", errors="ignore").strip()
                parts = line.split(",")
                if len(parts) == 3:
                    self.raw_x = int(parts[0])
                    self.raw_y = int(parts[1])
                    self.btn_pressed = (int(parts[2]) == 1)
                    # Фиксируем выстрел только в момент нажатия (фронт 0 -> 1)
                    if self.btn_pressed and not self.prev_btn:
                        shot_triggered = True
                    self.prev_btn = self.btn_pressed
        except (serial.SerialException, OSError):
            self.close()
        except ValueError:
            pass

        return shot_triggered

    def calibrate_center(self):
        """Запоминает текущее положение стика как нулевой центр."""
        if self.is_connected():
            self.center_x = self.raw_x
            self.center_y = self.raw_y

    def get_velocity(self):
        """Возвращает смещение (dx, dy) за один кадр с учётом мёртвой зоны."""
        if not self.is_connected():
            return 0.0, 0.0

        dx_raw = self.raw_x - self.center_x
        dy_raw = self.raw_y - self.center_y

        def apply_deadzone(val):
            if abs(val) < JOYSTICK_DEADZONE:
                return 0.0
            sign = 1 if val > 0 else -1
            norm = min(1.0, (abs(val) - JOYSTICK_DEADZONE) / (512.0 - JOYSTICK_DEADZONE))
            return sign * norm * JOYSTICK_SPEED

        vx = apply_deadzone(dx_raw) * (-1 if INVERT_X else 1)
        vy = apply_deadzone(dy_raw) * (-1 if INVERT_Y else 1)
        return vx, vy

    def is_connected(self):
        return self.ser is not None and self.ser.is_open

    def close(self):
        if self.ser is not None:
            try:
                self.ser.close()
            except Exception:
                pass
        self.ser = None
        self.port_name = None
        self.btn_pressed = False
        self.prev_btn = False

def load_leaderboard():
    default_data = {d: {} for d in DIFFICULTIES}
    if os.path.exists(LEADERBOARD_FILE):
        try:
            with open(LEADERBOARD_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if all(d in data for d in DIFFICULTIES):
                    return data
        except (json.JSONDecodeError, KeyError):
            pass
    return default_data

def save_score(difficulty, name, score, best_time):
    if not name.strip():
        name = "Игрок"
    data = load_leaderboard()
    diff_data = data[difficulty]

    if name in diff_data:
        if score > diff_data[name]["score"]:
            diff_data[name]["score"] = score
        if best_time is not None:
            if diff_data[name]["best_time"] is None or best_time < diff_data[name]["best_time"]:
                diff_data[name]["best_time"] = round(best_time, 3)
    else:
        diff_data[name] = {
            "score": score,
            "best_time": round(best_time, 3) if best_time is not None else None
        }

    with open(LEADERBOARD_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=4)

def calculate_points(reaction_time, difficulty, wave_size):
    settings = DIFFICULTY_SETTINGS[difficulty]
    bonus = settings["extra_time_per_target"] * (wave_size - 1)
    max_react = settings["max_reaction"] + bonus
    lifetime = settings["lifetime"] + bonus

    if reaction_time <= max_react:
        return 10000
    elif reaction_time <= lifetime:
        ratio = (lifetime - reaction_time) / (lifetime - max_react)
        return int(1000 + 9000 * ratio)
    return 0

class Target:
    def __init__(self, radius, existing_targets):
        self.radius = radius
        margin = self.radius + 30
        for _ in range(60):
            x = random.randint(margin, WIDTH - margin)
            y = random.randint(margin + 65, HEIGHT - margin)
            if all(math.hypot(x - t.x, y - t.y) > self.radius * 2.15 for t in existing_targets):
                self.x, self.y = x, y
                break
        else:
            self.x = random.randint(margin, WIDTH - margin)
            self.y = random.randint(margin + 65, HEIGHT - margin)

    def draw(self, surface, is_group):
        main_color = ORANGE if is_group else RED
        pygame.draw.circle(surface, main_color, (self.x, self.y), self.radius)
        pygame.draw.circle(surface, WHITE, (self.x, self.y), int(self.radius * 0.65))
        pygame.draw.circle(surface, main_color, (self.x, self.y), int(self.radius * 0.3))

    def is_clicked(self, pos):
        return math.hypot(pos[0] - self.x, pos[1] - self.y) <= self.radius

def draw_crosshair(surface, pos):
    cx, cy = int(pos[0]), int(pos[1])
    gap = 5
    length = 11
    thickness = 2

    pygame.draw.line(surface, BLACK, (cx - gap - length - 1, cy), (cx - gap + 1, cy), thickness + 2)
    pygame.draw.line(surface, BLACK, (cx + gap - 1, cy), (cx + gap + length + 1, cy), thickness + 2)
    pygame.draw.line(surface, BLACK, (cx, cy - gap - length - 1), (cx, cy - gap + 1), thickness + 2)
    pygame.draw.line(surface, BLACK, (cx, cy + gap - 1), (cx, cy + gap + length + 1), thickness + 2)

    pygame.draw.line(surface, CROSSHAIR_COLOR, (cx - gap - length, cy), (cx - gap, cy), thickness)
    pygame.draw.line(surface, CROSSHAIR_COLOR, (cx + gap, cy), (cx + gap + length, cy), thickness)
    pygame.draw.line(surface, CROSSHAIR_COLOR, (cx, cy - gap - length), (cx, cy - gap), thickness)
    pygame.draw.line(surface, CROSSHAIR_COLOR, (cx, cy + gap), (cx, cy + gap + length), thickness)
    pygame.draw.circle(surface, BLACK, (cx, cy), 3)
    pygame.draw.circle(surface, CROSSHAIR_COLOR, (cx, cy), 2)

def draw_text(text, font, color, x, y, center=True):
    img = font.render(text, True, color)
    rect = img.get_rect(center=(x, y)) if center else img.get_rect(topleft=(x, y))
    screen.blit(img, rect)
    return rect

def spawn_wave(difficulty):
    settings = DIFFICULTY_SETTINGS[difficulty]
    min_c, max_c = settings["count_range"]
    count = random.randint(min_c, max_c)
    wave_targets = []
    for _ in range(count):
        wave_targets.append(Target(settings["radius"], wave_targets))
    return wave_targets, count

def main():
    state = "MENU"
    player_name = ""
    input_active = False
    diff_index = 0

    score = 0
    best_reaction = None
    waves_completed = 0
    targets = []
    wave_size = 1
    wave_spawn_time = 0.0
    next_wave_delay = 0.0

    # Координаты игрового прицела
    aim_x, aim_y = float(WIDTH // 2), float(HEIGHT // 2)
    joystick = JoystickController(baudrate=115200)
    joystick.try_connect()

    input_box = pygame.Rect(WIDTH // 2 - 220, 175, 440, 55)
    diff_box = pygame.Rect(WIDTH // 2 - 220, 255, 440, 55)
    start_box = pygame.Rect(WIDTH // 2 - 220, 335, 440, 70)

    def start_game(now):
        nonlocal state, score, best_reaction, waves_completed, targets, next_wave_delay, aim_x, aim_y
        state = "PLAYING"
        score = 0
        best_reaction = None
        waves_completed = 0
        targets = []
        next_wave_delay = now + 0.4
        aim_x, aim_y = float(WIDTH // 2), float(HEIGHT // 2)
        joystick.calibrate_center()

    running = True
    while running:
        current_time = pygame.time.get_ticks() / 1000.0
        screen.fill(WHITE)

        # Обновляем состояние Arduino
        joy_shot = joystick.update(current_time)
        mouse_shot = False

        pygame.mouse.set_visible(state != "PLAYING")

        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                running = False

            if state == "MENU":
                if event.type == pygame.MOUSEBUTTONDOWN:
                    input_active = input_box.collidepoint(event.pos)

                    if diff_box.collidepoint(event.pos):
                        diff_index = (diff_index + 1) % len(DIFFICULTIES)

                    if start_box.collidepoint(event.pos):
                        start_game(current_time)

                if event.type == pygame.KEYDOWN and input_active:
                    if event.key == pygame.K_BACKSPACE:
                        player_name = player_name[:-1]
                    elif len(player_name) < 16 and event.unicode.isprintable():
                        player_name += event.unicode

            elif state == "PLAYING":
                if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    mouse_shot = True

            elif state == "GAMEOVER":
                if event.type == pygame.MOUSEBUTTONDOWN:
                    state = "MENU"

        # Нажатие кнопки джойстика также работает для старта раунда и выхода из экрана итогов
        if state == "MENU" and joy_shot:
            start_game(current_time)
        elif state == "GAMEOVER" and joy_shot:
            state = "MENU"

        if state == "MENU":
            draw_text("AIM TRAINER", font_large, BLACK, WIDTH // 2, 60)

            # Индикатор статуса подключения джойстика
            if joystick.is_connected():
                status_text = f"Управление: Джойстик Arduino ({joystick.port_name})"
                status_color = GREEN
            else:
                status_text = "Управление: Мышь (джойстик не обнаружен)"
                status_color = GRAY
            draw_text(status_text, font_small, status_color, WIDTH // 2, 108)

            draw_text("Введите имя:", font_small, GRAY, WIDTH // 2, 150)
            pygame.draw.rect(screen, BLUE if input_active else GRAY, input_box, 3, border_radius=10)
            display_name = player_name if player_name else "Кликните для ввода..."
            draw_text(display_name, font_medium, BLACK if player_name else GRAY, input_box.centerx, input_box.centery)

            diff = DIFFICULTIES[diff_index]
            settings = DIFFICULTY_SETTINGS[diff]
            pygame.draw.rect(screen, LIGHT_GRAY, diff_box, border_radius=10)
            draw_text(f"Сложность: {diff}", font_medium, BLACK, diff_box.centerx, diff_box.centery)

            extra_info = " | Мульти-цели (до 3 шт, +0.15с)" if diff == "Тяжёлая" else ""
            info_text = f"Раунд: {TOTAL_WAVES} волн | Время: {int(settings['lifetime'])}с | Реакция: {settings['max_reaction']}с{extra_info}"
            draw_text(info_text, font_small, BLUE, WIDTH // 2, 428)

            pygame.draw.rect(screen, GREEN, start_box, border_radius=10)
            draw_text("СТАРТ", font_large, WHITE, start_box.centerx, start_box.centery)

            draw_text("ТАБЛИЦА ЛИДЕРОВ (ТОП-3)", font_medium, BLACK, WIDTH // 2, 480)
            lb = load_leaderboard()
            col_width = (WIDTH - 200) // 3
            start_x = 100

            for i, d_name in enumerate(DIFFICULTIES):
                col_x = start_x + col_width * i + col_width // 2
                pygame.draw.rect(screen, LIGHT_GRAY, (start_x + col_width * i + 20, 510, col_width - 40, 350), border_radius=12)
                draw_text(d_name.upper(), font_medium, BLUE, col_x, 545)

                sorted_lb = sorted(lb[d_name].items(), key=lambda item: item[1]["score"], reverse=True)[:3]
                y_offset = 600
                if not sorted_lb:
                    draw_text("Нет рекордов", font_small, GRAY, col_x, y_offset)
                else:
                    for idx, (name, stats) in enumerate(sorted_lb, 1):
                        b_time = f"{stats['best_time']}с" if stats['best_time'] is not None else "-"
                        draw_text(f"{idx}. {name}", font_small, BLACK, col_x, y_offset)
                        draw_text(f"{stats['score']} очк. ({b_time})", font_small, GRAY, col_x, y_offset + 28)
                        y_offset += 85

        elif state == "PLAYING":
            diff = DIFFICULTIES[diff_index]
            settings = DIFFICULTY_SETTINGS[diff]

            # Обновление координат прицела от джойстика или мыши
            if joystick.is_connected():
                vx, vy = joystick.get_velocity()
                aim_x = max(15.0, min(WIDTH - 15.0, aim_x + vx))
                aim_y = max(75.0, min(HEIGHT - 15.0, aim_y + vy))
            else:
                mx, my = pygame.mouse.get_pos()
                aim_x, aim_y = float(mx), float(my)

            # Обработка выстрела (с кнопки джойстика или левой кнопки мыши)
            if (joy_shot or mouse_shot) and targets:
                for target in reversed(targets):
                    if target.is_clicked((aim_x, aim_y)):
                        targets.remove(target)
                        if not targets:
                            reaction = current_time - wave_spawn_time
                            score += calculate_points(reaction, diff, wave_size)
                            if best_reaction is None or reaction < best_reaction:
                                best_reaction = reaction
                            waves_completed += 1
                            next_wave_delay = current_time + random.uniform(0.3, 0.8)
                        break

            if waves_completed >= TOTAL_WAVES:
                save_score(diff, player_name, score, best_reaction)
                state = "GAMEOVER"
            else:
                if not targets and current_time >= next_wave_delay:
                    targets, wave_size = spawn_wave(diff)
                    wave_spawn_time = current_time

                if targets:
                    bonus = settings["extra_time_per_target"] * (wave_size - 1)
                    max_lifetime = settings["lifetime"] + bonus
                    if (current_time - wave_spawn_time) > max_lifetime:
                        targets = []
                        waves_completed += 1
                        next_wave_delay = current_time + random.uniform(0.3, 0.8)

                for target in targets:
                    target.draw(screen, wave_size > 1)

                pygame.draw.rect(screen, LIGHT_GRAY, (0, 0, WIDTH, 60))
                draw_text(f"Волна: {min(waves_completed + 1, TOTAL_WAVES)}/{TOTAL_WAVES}", font_medium, BLACK, 160, 30)
                draw_text(f"Очки: {score}", font_medium, BLACK, WIDTH // 2, 30)
                best_str = f"{best_reaction:.2f}с" if best_reaction else "-"
                draw_text(f"Рекорд: {best_str}", font_medium, BLUE, WIDTH - 190, 30)

                draw_crosshair(screen, (aim_x, aim_y))

        elif state == "GAMEOVER":
            draw_text("РАУНД ЗАВЕРШЁН!", font_large, GREEN, WIDTH // 2, 260)
            draw_text(f"Игрок: {player_name if player_name else 'Игрок'} ({DIFFICULTIES[diff_index]})", font_medium, BLACK, WIDTH // 2, 360)
            draw_text(f"Набрано очков: {score} из {TOTAL_WAVES * 10000}", font_large, BLUE, WIDTH // 2, 440)
            best_str = f"{best_reaction:.3f} сек." if best_reaction else "нет попаданий"
            draw_text(f"Лучшая реакция: {best_str}", font_medium, BLACK, WIDTH // 2, 520)
            draw_text("Нажмите кнопку выстрела или мышь, чтобы вернуться в меню", font_small, GRAY, WIDTH // 2, 650)

        pygame.display.flip()
        clock.tick(60)

    joystick.close()
    pygame.quit()

if __name__ == "__main__":
    main()

