"""A small window to look at on the remote desktop: the device's name, a clock
and a counter you can click, so you can see that input reaches the device."""

import platform
import time
import tkinter as tk

root = tk.Tk()
root.title(f"Celeste desktop on {platform.node()}")
root.geometry("640x360+40+40")
root.configure(background="#1e1e2e")

style = {"background": "#1e1e2e", "foreground": "#cdd6f4"}
tk.Label(root, text=platform.node(), font=("DejaVu Sans", 28, "bold"), **style).pack(pady=(32, 8))
clock = tk.Label(root, font=("DejaVu Sans Mono", 40), **style)
clock.pack()

clicks = tk.IntVar(value=0)
tk.Button(
    root,
    textvariable=clicks,
    font=("DejaVu Sans", 20),
    width=8,
    command=lambda: clicks.set(clicks.get() + 1),
).pack(pady=24)


def tick():
    clock.configure(text=time.strftime("%H:%M:%S"))
    root.after(200, tick)


tick()
root.mainloop()
