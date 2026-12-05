"""Resolve paths recorded in released training runs after moving the workspace."""

from pathlib import Path, PurePosixPath, PureWindowsPath


PROJECT_ROOT = Path(__file__).resolve().parents[1]
MODEL_LAYOUTS = {
    'qwen35': ('models-ready/training/Qwen3.5-4B',),
    'qwen3vl': ('models-ready/training/Qwen3-VL-4B-Instruct-bnb-4bit',
                 'work/local-vlm/training/Qwen3-VL-4B-Instruct-bnb-4bit'),
}


def training_image(recorded, data_directory):
    """Load a relative image or locate the current copy of a released fixture."""
    path = Path(recorded)
    windows_path = PureWindowsPath(recorded)
    if windows_path.is_absolute() or PurePosixPath(recorded).is_absolute():
        parts = windows_path.parts
        for index in range(len(parts) - 3):
            if tuple(part.lower() for part in parts[index:index + 2]) != ('shanhe', 'runtime'):
                continue
            if '..' in parts[index + 2:]:
                break
            current = PROJECT_ROOT.joinpath(*parts[index:])
            if current.is_file():
                return current
            break
        return path
    if "\\" in str(recorded) and path.parts != windows_path.parts:
        path = Path(*windows_path.parts)
    return Path(data_directory) / path


def model_location(variant, path):
    """Use a stable location for the bundled base and keep custom paths explicit."""
    path = Path(path)
    path = Path(path).resolve()
    layouts = MODEL_LAYOUTS[variant]
    if any(path == (PROJECT_ROOT / layout).resolve() for layout in layouts):
        return layouts[0]
    return str(path)


def same_model_location(variant, saved, current):
    if saved == current:
        return True
    layouts = MODEL_LAYOUTS[variant]
    if current != layouts[0]:
        return False
    old = PureWindowsPath(saved)
    if not (old.is_absolute() or PurePosixPath(saved).is_absolute()):
        return False
    for layout in map(PureWindowsPath, layouts):
        if PureWindowsPath(*old.parts[-len(layout.parts):]) == layout:
            return True
    return False
