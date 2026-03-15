"""Common display utilities for consistent video window sizing and text rendering."""

from typing import Optional
import cv2
import numpy as np


class DisplayConfig:
    """Configuration for consistent video display across scripts."""
    
    def __init__(self, config: dict):
        """Initialize from config dictionary.
        
        Args:
            config: Full config dict from config.yaml
        """
        display_cfg = config.get("display", {})
        
        # Window sizing
        self.max_window_size = display_cfg.get("max_window_size", 1200)
        
        # Text settings
        text_cfg = display_cfg.get("text", {})
        self.text_scale = text_cfg.get("scale", 1.4)
        self.text_thickness = text_cfg.get("thickness", 3)
        self.text_line_height = text_cfg.get("line_height", 55)
        self.text_padding = text_cfg.get("padding", 20)
        
        # Banner settings
        banner_cfg = display_cfg.get("banner", {})
        self.banner_scale = banner_cfg.get("scale", 2.0)
        self.banner_thickness = banner_cfg.get("thickness", 4)
        self.banner_height = banner_cfg.get("height", 120)
        
        # Fixed settings
        self.font = cv2.FONT_HERSHEY_SIMPLEX
        self.text_color = (255, 255, 255)
        self.bg_color = (0, 0, 0)
        self.alpha = 0.65
        self.banner_bg_color = (0, 0, 200)
        self.banner_text_color = (255, 255, 255)


def scale_frame_for_display(frame: np.ndarray, max_size: int) -> tuple[np.ndarray, float]:
    """Scale frame to fit within max dimension while maintaining aspect ratio.
    
    Args:
        frame: Input frame
        max_size: Maximum width or height in pixels
    
    Returns:
        (scaled_frame, scale_factor)
    """
    height, width = frame.shape[:2]
    max_dim = max(height, width)
    
    if max_dim <= max_size:
        return frame, 1.0
    
    scale = max_size / max_dim
    new_width = int(width * scale)
    new_height = int(height * scale)
    
    scaled = cv2.resize(frame, (new_width, new_height), interpolation=cv2.INTER_AREA)
    return scaled, scale


def draw_text_overlay(
    frame: np.ndarray,
    lines: list[str],
    config: DisplayConfig,
    banner_text: Optional[str] = None,
) -> np.ndarray:
    """Draw text overlay with consistent styling.
    
    Args:
        frame: Frame to draw on
        lines: Lines of text to display
        config: Display configuration
        banner_text: Optional banner text at top
    
    Returns:
        Frame with overlay
    """
    if not lines:
        return frame
    
    annotated = frame.copy()
    
    # Draw banner if provided
    banner_offset = 0
    if banner_text:
        banner_offset = config.banner_height
        cv2.rectangle(
            annotated,
            (0, 0),
            (annotated.shape[1], config.banner_height),
            config.banner_bg_color,
            thickness=-1,
        )
        text_size = cv2.getTextSize(
            banner_text,
            config.font,
            config.banner_scale,
            config.banner_thickness
        )[0]
        text_x = max(config.text_padding, (annotated.shape[1] - text_size[0]) // 2)
        text_y = (config.banner_height + text_size[1]) // 2
        cv2.putText(
            annotated,
            banner_text,
            (text_x, text_y),
            config.font,
            config.banner_scale,
            config.banner_text_color,
            config.banner_thickness,
            lineType=cv2.LINE_AA,
        )
    
    # Calculate text box size
    max_width = 0
    for line in lines:
        text_size, _ = cv2.getTextSize(
            line,
            config.font,
            config.text_scale,
            config.text_thickness
        )
        max_width = max(max_width, text_size[0])
    
    box_width = max_width + config.text_padding * 2
    box_height = config.text_line_height * len(lines) + config.text_padding * 2
    
    # Draw semi-transparent background
    overlay = annotated.copy()
    top_left = (config.text_padding, config.text_padding + banner_offset)
    bottom_right = (
        config.text_padding + box_width,
        config.text_padding + banner_offset + box_height
    )
    cv2.rectangle(overlay, top_left, bottom_right, config.bg_color, thickness=-1)
    blended = cv2.addWeighted(overlay, config.alpha, annotated, 1 - config.alpha, 0)
    
    # Draw text lines
    y = config.text_padding + banner_offset + config.text_line_height - 6
    for line in lines:
        cv2.putText(
            blended,
            line,
            (config.text_padding * 2, y),
            config.font,
            config.text_scale,
            config.text_color,
            config.text_thickness,
            lineType=cv2.LINE_AA,
        )
        y += config.text_line_height
    
    return blended
