"""Antialiased shapes rendered at the Tk widget's native pixel dimensions."""
from functools import lru_cache

from PIL import Image, ImageDraw, ImageTk


SUPERSAMPLE = 4


def display(canvas, image):
    if not hasattr(canvas, "rendered_photo"):
        canvas.bind("<Destroy>", lambda event: setattr(event.widget, "rendered_photo", None), add="+")
    canvas.rendered_photo = ImageTk.PhotoImage(image, master=canvas)
    canvas.create_image(0, 0, image=canvas.rendered_photo, anchor="nw")


def corner_photos(canvas, image, size):
    width, height = image.size
    return tuple(
        ImageTk.PhotoImage(image.crop((x, y, x + size, y + size)), master=canvas)
        for x, y in ((0, 0), (width - size, 0), (0, height - size), (width - size, height - size))
    )


def place_corners(canvas, photos, x1, y1, x2, y2):
    for photo, x, y, anchor in zip(photos, (x1, x2, x1, x2), (y1, y1, y2, y2), ("nw", "ne", "sw", "se")):
        canvas.create_image(x, y, image=photo, anchor=anchor)


@lru_cache(maxsize=48)
def corners(radius):
    size = radius * SUPERSAMPLE
    corner = Image.new("L", (size, size))
    ImageDraw.Draw(corner).ellipse((0, 0, 2 * size - 1, 2 * size - 1), fill=255)
    corner = corner.resize((radius, radius), Image.Resampling.LANCZOS)
    return (corner, corner.transpose(Image.Transpose.FLIP_LEFT_RIGHT),
            corner.transpose(Image.Transpose.FLIP_TOP_BOTTOM), corner.transpose(Image.Transpose.ROTATE_180))


class CardRaster:
    """Paint large cards at 1× and supersample only their curved corners."""

    def __init__(self, width, height, background):
        self.image = Image.new("RGB", (width, height), background)

    def rounded(self, x1, y1, x2, y2, radius, *, fill, outline=None):
        if outline:
            self.shape((x1, y1, x2, y2), radius, outline)
            self.shape((x1 + 1, y1 + 1, x2 - 1, y2 - 1), radius - 1, fill)
        else:
            self.shape((x1, y1, x2, y2), radius, fill)

    def shape(self, bounds, radius, fill):
        x1, y1, x2, y2 = bounds
        w, h = x2 - x1, y2 - y1
        radius = min(radius, w // 2, h // 2)
        if w < 1 or h < 1:
            return
        if radius < 1:
            self.image.paste(fill, bounds)
            return
        mask = Image.new("L", (w, h), 255)
        locations = ((0, 0), (w - radius, 0), (0, h - radius), (w - radius, h - radius))
        for corner, location in zip(corners(radius), locations):
            mask.paste(corner, location)
        self.image.paste(fill, bounds, mask)

    def place(self, canvas):
        display(canvas, self.image)


class Raster:
    def __init__(self, width, height, background=None):
        self.size = (width, height)
        self.image = Image.new("RGBA", (width * SUPERSAMPLE, height * SUPERSAMPLE), background)
        self.draw = ImageDraw.Draw(self.image)

    def coords(self, values):
        return tuple(round(value * SUPERSAMPLE) for value in values)

    def rounded(self, x1, y1, x2, y2, radius, *, fill=None, outline=None, width=1):
        self.draw.rounded_rectangle(self.coords((x1, y1, x2, y2)), radius=round(radius * SUPERSAMPLE),
                                    fill=fill or None, outline=outline or None,
                                    width=max(1, round(width * SUPERSAMPLE)))

    def create_oval(self, *bounds, fill=None, outline=None, width=1):
        self.draw.ellipse(self.coords(bounds), fill=fill or None, outline=outline or None,
                          width=round(width * SUPERSAMPLE))

    def create_line(self, *coords, fill, width=1, capstyle=None, joinstyle=None):
        points = self.coords(coords)
        width = max(1, round(width * SUPERSAMPLE))
        self.draw.line(points, fill=fill, width=width, joint="curve" if joinstyle == "round" else None)
        if capstyle == "round":
            radius = (width - 1) / 2
            for x, y in (points[:2], points[-2:]):
                self.draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=fill)

    def photo(self, canvas):
        return ImageTk.PhotoImage(self.render(), master=canvas)

    def render(self, *, key=None, matte=None):
        image = self.image.resize(self.size, Image.Resampling.LANCZOS)
        if key is not None:
            # Windows color-keyed windows only remove exact matches. Blend
            # the fractional edge into the page color before applying the key.
            visible = image.getchannel("A").point([0] * 12 + [255] * 244)
            blended = Image.alpha_composite(Image.new("RGBA", self.size, matte), image)
            image = Image.new("RGB", self.size, key)
            image.paste(blended, mask=visible)
        return image

    def place(self, canvas, *, key=None, matte=None):
        display(canvas, self.render(key=key, matte=matte))
