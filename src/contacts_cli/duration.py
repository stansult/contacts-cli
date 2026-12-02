"""Human-readable durations; callers retain their existing display precision."""


def format_duration(seconds, *, precision=1):
    # Round before splitting units, carrying rounded seconds into minutes/hours.
    scale = 10**precision
    ticks = int(f"{max(0, seconds):.{precision}f}".replace(".", ""))
    hours, ticks = divmod(ticks, 3600 * scale)
    minutes, ticks = divmod(ticks, 60 * scale)
    seconds_text = f"{ticks / scale:.{precision}f}"
    if precision:
        seconds_text = seconds_text.rstrip("0").rstrip(".")
    parts = []
    if hours:
        parts.append(f"{hours}h")
    if minutes or hours and ticks:
        parts.append(f"{minutes}m")
    if ticks or not parts:
        parts.append(f"{seconds_text}s")
    return " ".join(parts)
