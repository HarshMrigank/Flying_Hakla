# main.py
import sys, time, asyncio
import pygame as pg
from pipe import Pipe
from hakla import Hakla

# ------------ Platform guards (desktop vs web) ------------
IS_WEB = sys.platform.startswith("emscripten")

# Center the window on desktop (web uses CSS)
if not IS_WEB:
    import os
    os.environ["SDL_VIDEO_CENTERED"] = "1"

# Mixer pre_init: tiny buffers can crackle on web; keep only on desktop
if not IS_WEB:
    pg.mixer.pre_init(44100, -16, 2, 256)

pg.init()
pg.mixer.set_num_channels(8)


class Game:
    def __init__(self):
        # -------- Window / canvas --------
        self.width = 600
        self.height = 768
        self.win = pg.display.set_mode((self.width, self.height))
        pg.display.set_caption("Flying Hakla 🎮")
        self.clock = pg.time.Clock()

        # -------- Scale / speed --------
        self.scale_factor_bg_ground = 1.5  # bg & ground
        self.scale_factor_hakla = 0.20
        self.scale_factor_pipe = 1.50
        self.move_speed = 220              # px/sec

        # -------- Entities --------
        self.hakla = Hakla(self.scale_factor_hakla)
        self.pipes = []

        # -------- State flags --------
        self.welcome_screen = True          # first boot overlay
        self.is_round_active = False        # a round is ongoing
        self.is_enter_pressed = False       # physics running (bird falling/flapping)
        self.game_over = False              # show Restart button when True
        self.death_played = False
        self.startMonitoring = False        # score gate

        # -------- Timers --------
        self.hakla_cooldown = 140          # ms between flap SFX
        self.last_hakla_ms = 0
        self.pipe_spawn_interval = 1.25    # seconds between spawns (time-based)
        self.pipe_spawn_accum = 0.0

        # -------- Assets --------
        self.setUpBgAndGround()
        self._load_audio()
        self._load_fonts()

        # Load BGM now; START after first user gesture (required by browsers)
        pg.mixer.music.load("assets/sfx/bgm.ogg")
        pg.mixer.music.set_volume(0.35)
        # Do NOT play here; will play after first click/keypress

        # Score
        self.score = 0
        self._update_score_text()

        # UI texts built after ground_y is known
        self._build_ui()

        # Position bird in idle pose
        self._reset_to_idle_pose()

    # ===================== MAIN LOOP (async for web) =====================
    async def main(self):
        last = time.perf_counter()
        while True:
            now = time.perf_counter()
            dt = now - last
            last = now

            # --- Event handling ---
            for event in pg.event.get():
                if event.type == pg.QUIT:
                    pg.quit()
                    return

                if event.type in (pg.KEYDOWN, pg.MOUSEBUTTONDOWN):
                    key = event.key if event.type == pg.KEYDOWN else None

                    # 1) Welcome -> transition to Press-to-Start (idle)
                    if self.welcome_screen:
                        self.welcome_screen = False
                        self.game_over = False
                        self.is_round_active = False
                        self.is_enter_pressed = False
                        self._reset_to_idle_pose()
                        # Start BGM only after first gesture (browser autoplay policy)
                        if not pg.mixer.music.get_busy():
                            pg.mixer.music.play(-1)
                        continue

                    # 2) Game Over -> show Restart; only restart when clicking the button or pressing Enter
                    if self.game_over:
                        if (event.type == pg.MOUSEBUTTONDOWN and self.restart_text_rect.collidepoint(event.pos)) or \
                           (event.type == pg.KEYDOWN and key == pg.K_RETURN):
                            self.restartGame(start_immediately=False)  # go back to press-to-start
                        continue

                    # 3) Press-to-Start (idle, not game over)
                    if (not self.is_enter_pressed) and (not self.is_round_active) and (not self.game_over):
                        # any key or click starts a round
                        self.start_round()
                        continue

                    # 4) Active gameplay: flap on SPACE or click
                    if self.is_enter_pressed and self.is_round_active:
                        if (event.type == pg.MOUSEBUTTONDOWN) or (event.type == pg.KEYDOWN and key == pg.K_SPACE):
                            self._flap_with_sound(dt)

            # --- Updates ---
            self.updateEverything(dt)
            self.checkCollision()
            self.checkScore()

            # --- Draw ---
            self.DrawEverything()
            pg.display.flip()

            # 60 FPS target + cooperative yield (critical on web)
            self.clock.tick(60)
            await asyncio.sleep(0)

    # ===================== AUDIO / UI =====================
    def _load_audio(self):
        self.sfx_point   = pg.mixer.Sound("assets/sfx/point.wav")
        self.sfx_hakla   = pg.mixer.Sound("assets/sfx/hakla.wav")
        self.sfx_death   = pg.mixer.Sound("assets/sfx/death.wav")
        self.sfx_restart = pg.mixer.Sound("assets/sfx/restart.wav")
        self.sfx_point.set_volume(0.7)
        self.sfx_hakla.set_volume(0.8)
        self.sfx_death.set_volume(1.0)
        self.sfx_restart.set_volume(0.9)
        # Dedicated channels
        self.chan_hakla = pg.mixer.Channel(1)
        self.chan_point = pg.mixer.Channel(2)
        self.chan_fx    = pg.mixer.Channel(3)
        self.chan_ui    = pg.mixer.Channel(4)

    def _load_fonts(self):
        self.font = pg.font.Font("assets/font.ttf", 28)
        self.big_font = pg.font.Font("assets/font.ttf", 40)

    def _build_ui(self):
        self.restart_text = self.font.render("Restart", True, (0, 0, 0))
        self.restart_text_rect = self.restart_text.get_rect(center=(self.width // 2, self.ground_y - 30))
        self.start_text = self.font.render("Press SPACE or Click", True, (0, 0, 0))
        self.start_text_rect = self.start_text.get_rect(center=(self.width // 2, self.height // 2))
        self.welcome_title = self.big_font.render("🎮 Flying Hakla 🎮", True, (0, 0, 0))
        self.welcome_title_rect = self.welcome_title.get_rect(center=(self.width // 2, self.height // 2 - 80))

    def _update_score_text(self):
        self.score_text = self.font.render(f"Score : {self.score}", True, (0, 0, 0))
        self.score_text_rect = self.score_text.get_rect(center=(100, 30))

    # ===================== GAME ACTIONS =====================
    def start_round(self):
        """Begin a new round immediately after Press-to-Start."""
        self.game_over = False
        self.is_round_active = True
        self.is_enter_pressed = True
        self.hakla.update_on = True
        self.death_played = False
        # Ensure BGM is running (desktop case)
        if not pg.mixer.music.get_busy():
            pg.mixer.music.play(-1)

    def _flap_with_sound(self, dt):
        # Keep dt to match your Hakla.flap(dt)
        self.hakla.flap(dt)
        now = pg.time.get_ticks()
        if (now - self.last_hakla_ms) >= self.hakla_cooldown:
            if not self.chan_hakla.get_busy():
                self.chan_hakla.play(self.sfx_hakla)
            self.last_hakla_ms = now

    def restartGame(self, start_immediately: bool = False):
        """Reset the game and optionally start a new round immediately (we keep default = False)."""
        # stop lingering sounds & play UI
        self.chan_fx.stop()
        self.chan_hakla.stop()
        self.chan_ui.play(self.sfx_restart)

        # reset state
        self.score = 0
        self._update_score_text()
        self.is_enter_pressed = False
        self.is_round_active = False
        self.game_over = False           # <— leaving game-over screen
        self.death_played = False
        self.startMonitoring = False

        self.hakla.resetPosition()
        self.hakla.update_on = False

        self.pipes.clear()
        self.pipe_spawn_accum = 0.0      # new spawn timer starts fresh

        # After restart, we intentionally go to Press-to-Start (idle)
        # Only auto-start if explicitly requested
        if start_immediately:
            self.start_round()

    def _game_over(self):
        """Enter game-over state; show Restart button; keep BGM playing."""
        self.hakla.update_on = False
        self.is_enter_pressed = False
        self.is_round_active = False
        self.game_over = True
        self.chan_hakla.stop()
        if not self.death_played:
            self.chan_fx.stop()
            self.chan_fx.play(self.sfx_death)
            self.death_played = True

    def _reset_to_idle_pose(self):
        self.hakla.resetPosition()
        self.hakla.update_on = False

    # ===================== RULES =====================
    def checkScore(self):
        if not self.is_enter_pressed or not self.pipes:
            return
        first = self.pipes[0]
        pipe_center_x = first.rect_down.centerx
        # Arm when the bird is before the center; award once it crosses
        if (not self.startMonitoring) and (self.hakla.rect.centerx < pipe_center_x):
            self.startMonitoring = True
        if self.startMonitoring and self.hakla.rect.centerx >= pipe_center_x:
            self.startMonitoring = False
            self.score += 1
            self._update_score_text()
            self.chan_point.play(self.sfx_point)

    def checkCollision(self):
        # Don’t die on menus or game-over screens
        if not self.is_enter_pressed or not self.is_round_active:
            return
        # ground / ceiling
        if self.hakla.rect.bottom >= self.ground_y or self.hakla.rect.top <= 0:
            self._game_over()
            return
        # pipes
        if self.pipes:
            first = self.pipes[0]
            if self.hakla.rect.colliderect(first.rect_down) or self.hakla.rect.colliderect(first.rect_up):
                self._game_over()
                return

    # ===================== UPDATE / DRAW =====================
    def updateEverything(self, dt):
        # move ground only when playing
        if self.is_enter_pressed and self.is_round_active:
            dx = int(self.move_speed * dt)
            self.ground1_rect.x -= dx
            self.ground2_rect.x -= dx
            if self.ground1_rect.right <= 0:
                self.ground1_rect.x = self.ground2_rect.right
            if self.ground2_rect.right <= 0:
                self.ground2_rect.x = self.ground1_rect.right

            # spawn pipes by elapsed time (stable on web)
            self.pipe_spawn_accum += dt
            if self.pipe_spawn_accum >= self.pipe_spawn_interval:
                # Prefer new signature with clamped limits if available
                try:
                    self.pipes.append(
                        Pipe(
                            self.scale_factor_pipe,
                            self.move_speed,
                            top_limit=40,
                            bottom_limit=self.ground_y - 90
                        )
                    )
                except TypeError:
                    # Fall back to your original signature
                    self.pipes.append(Pipe(self.scale_factor_pipe, self.move_speed))
                self.pipe_spawn_accum = 0.0

            # move & prune pipes
            for pipe in self.pipes:
                pipe.update(dt)
            if self.pipes and self.pipes[0].rect_up.right < 0:
                self.pipes.pop(0)

        # bird updates every frame; gravity applies only when update_on=True
        self.hakla.update(dt)

    def DrawEverything(self):
        # Draw background aligned to the canvas; no negative y
        self.win.blit(self.bg_img, (0, 0))
        for p in self.pipes:
            p.draw(self.win)
        self.win.blit(self.ground1_img, self.ground1_rect)
        self.win.blit(self.ground2_img, self.ground2_rect)
        self.win.blit(self.hakla.image, self.hakla.rect)
        self.win.blit(self.score_text, self.score_text_rect)

        if self.welcome_screen:
            self._draw_welcome()
        elif self.game_over:
            # After death: show restart button
            self._draw_restart_prompt()
        elif (not self.is_enter_pressed) and (not self.is_round_active):
            # Press-to-Start (idle)
            self._draw_start_prompt()

    def _draw_welcome(self):
        overlay = pg.Surface((self.width, self.height))
        overlay.set_alpha(200)
        overlay.fill((255, 255, 255))
        self.win.blit(overlay, (0, 0))
        self.win.blit(self.welcome_title, self.welcome_title_rect)
        self.win.blit(self.start_text, self.start_text_rect)

    def _draw_start_prompt(self):
        self.win.blit(self.start_text, self.start_text_rect)

    def _draw_restart_prompt(self):
        self.win.blit(self.restart_text, self.restart_text_rect)

    # ===================== ASSETS / LAYOUT =====================
    def setUpBgAndGround(self):
        # Convert alpha on ground for nicer edges
        self.bg_img = pg.transform.scale_by(pg.image.load("assets/bg.png").convert(), self.scale_factor_bg_ground)
        self.ground1_img = pg.transform.scale_by(pg.image.load("assets/ground.png").convert_alpha(), self.scale_factor_bg_ground)
        self.ground2_img = pg.transform.scale_by(pg.image.load("assets/ground.png").convert_alpha(), self.scale_factor_bg_ground)

        # Rects
        self.ground1_rect = self.ground1_img.get_rect()
        self.ground2_rect = self.ground2_img.get_rect()

        # Dynamic ground Y from sprite height (no hardcoded 585)
        ground_h = self.ground1_img.get_height()
        self.ground_y = self.height - ground_h

        # Tile ground
        self.ground1_rect.topleft = (0, self.ground_y)
        self.ground2_rect.topleft = (self.ground1_rect.right, self.ground_y)


if __name__ == "__main__":
    game = Game()
    # Async loop is friendlier to browsers (pygbag)
    asyncio.run(game.main())
