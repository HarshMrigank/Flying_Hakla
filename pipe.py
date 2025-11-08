import pygame as pg
from random import randint

class Pipe:
    def __init__(self, scale_factor_pipe, move_speed):
        self.img_up = pg.transform.scale_by(pg.image.load("assets/akshay_up.png").convert_alpha(), scale_factor_pipe)
        self.img_down = pg.transform.scale_by(pg.image.load("assets/akshay_down.png").convert_alpha(), scale_factor_pipe)
        self.rect_up = self.img_up.get_rect()
        self.rect_down = self.img_down.get_rect()
        self.pipe_distance = 200
        self.rect_up.y = randint(250, 520)
        self.rect_up.x = 600
        self.rect_down.y = self.rect_up.y - self.pipe_distance - self.rect_up.height
        self.rect_down.x = 600
        self.move_speed = move_speed

    def draw(self, win):
        win.blit(self.img_up, self.rect_up)
        win.blit(self.img_down, self.rect_down)

    def update(self, dt):
        dx = int(self.move_speed * dt)
        self.rect_up.x   -= dx
        self.rect_down.x -= dx
