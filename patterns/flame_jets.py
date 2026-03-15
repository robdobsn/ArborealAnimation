"""Flame jets animation - jets of licking flame shooting up from the base."""

from __future__ import annotations

from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry


@AnimationRegistry.register
class FlameJetsAnimation(Animation):
    """Bright flame jets licking up from the base of the tree."""
    
    metadata = AnimationMetadata(
        name="flame_jets",
        description="Bright jets of flame licking up from the base",
        parameters={
            "num_concurrent_jets": "Maximum concurrent flame jets",
            "base_color": "Base colour of flame jets (RGB 0-255)",
        },
        param_defs=[
            ParamDef("num_concurrent_jets", "Concurrent Jets", "int", 30, 1, 50, 1, "Number of concurrent flame jets"),
            ParamDef("base_color", "Jet Colour", "color", [255, 179, 0], description="Base colour of flame jets"),
        ],
    )

    def configure(self, **kwargs: Any) -> None:
        self.jet_speed = float(kwargs.get("jet_speed_mm_s", 1500.0))
        self.spawn_rate = float(kwargs.get("spawn_rate", 3.0))
        num_jets_param = int(kwargs.get("num_concurrent_jets", 30))
        self.num_jets = max(1, min(50, num_jets_param))
        
        base_color_raw = kwargs.get("base_color", [255, 179, 0])
        if isinstance(base_color_raw, (list, tuple)) and len(base_color_raw) == 3:
            base = np.array(base_color_raw, dtype=float) / 255.0
        else:
            base = np.array([1.0, 0.7, 0.0])
        
        # Get LED positions
        self.z = self.led_positions[:, 2]
        self.x = self.led_positions[:, 0]
        self.y = self.led_positions[:, 1]
        
        # Tree dimensions
        self.z_min = float(np.min(self.z))
        self.z_max = float(np.max(self.z))
        self.tree_height = self.z_max - self.z_min
        
        # Track active flame jets
        self.jet_positions = np.full(self.num_jets, self.z_min)
        self.jet_active = np.zeros(self.num_jets, dtype=bool)
        self.jet_max_height = np.zeros(self.num_jets)
        self.jet_width = np.zeros(self.num_jets)
        self.jet_x_offset = np.zeros(self.num_jets)
        self.jet_y_offset = np.zeros(self.num_jets)
        self.jet_brightness = np.ones(self.num_jets)
        
        # Flame colours derived from base colour
        self.flame_colors = np.array([
            np.clip(base * 1.4 + np.array([0.15, 0.15, 0.0]), 0.0, 1.0),
            np.clip(base * 1.2 + np.array([0.05, 0.05, 0.0]), 0.0, 1.0),
            np.clip(base, 0.0, 1.0),
            base * 0.7,
        ])
        
        # Per-LED flicker parameters
        n_leds = len(self.z)
        self.led_flicker_freq = np.random.uniform(8.0, 15.0, n_leds)
        self.led_flicker_phase = np.random.uniform(0, 2 * np.pi, n_leds)

    def update(self, elapsed: float, dt: float) -> np.ndarray:
        """Update flame jets animation.
        
        Returns:
            RGB colors array of shape (n_leds, 3)
        """
        n_leds = len(self.z)
        colors = np.zeros((n_leds, 3), dtype=np.float32)
        
        # Spawn new jets randomly
        if np.random.random() < self.spawn_rate * dt:
            # Find an inactive jet to activate
            inactive = np.where(~self.jet_active)[0]
            if len(inactive) > 0:
                j = inactive[0]
                self.jet_positions[j] = self.z_min
                self.jet_active[j] = True
                self.jet_max_height[j] = np.random.uniform(self.tree_height * 0.3, self.tree_height * 0.9)
                self.jet_width[j] = np.random.uniform(80.0, 150.0)  # Narrow jets
                self.jet_x_offset[j] = np.random.uniform(-500.0, 500.0)
                self.jet_y_offset[j] = np.random.uniform(-500.0, 500.0)
                self.jet_brightness[j] = np.random.uniform(0.9, 1.0)
        
        # Update active jets
        distance_moved = dt * self.jet_speed
        
        for j in range(self.num_jets):
            if not self.jet_active[j]:
                continue
            
            # Move jet upward
            self.jet_positions[j] += distance_moved
            
            # Deactivate if it reaches its max height
            height_traveled = self.jet_positions[j] - self.z_min
            if height_traveled >= self.jet_max_height[j]:
                self.jet_active[j] = False
                continue
            
            # Calculate jet properties
            jet_base_z = self.z_min
            jet_top_z = self.jet_positions[j]
            jet_length = jet_top_z - jet_base_z
            
            # Light LEDs in jet path
            for i in range(n_leds):
                led_z = self.z[i]
                
                # Check if LED is within vertical extent of jet
                if led_z < jet_base_z or led_z > jet_top_z:
                    continue
                
                # Position within jet (0 at base, 1 at tip)
                jet_position = (led_z - jet_base_z) / max(jet_length, 1.0)
                
                # Jet tapers slightly toward tip (but stays mostly narrow)
                taper_factor = 1.0 - jet_position * 0.3
                jet_width_at_height = self.jet_width[j] * taper_factor
                
                # Check horizontal distance from jet center
                dx = self.x[i] - self.jet_x_offset[j]
                dy = self.y[i] - self.jet_y_offset[j]
                horizontal_dist = np.sqrt(dx**2 + dy**2)
                
                if horizontal_dist > jet_width_at_height:
                    continue
                
                # Intensity based on position - MINIMAL FADE
                horizontal_fade = 0.9 + 0.1 * (1.0 - (horizontal_dist / jet_width_at_height))
                
                # All bright - no dimming
                tip_boost = 1.0  # Maximum brightness everywhere
                
                # Choose color based on position (yellow at tip, orange-red at base)
                if jet_position > 0.7:
                    jet_color = self.flame_colors[0]  # Bright yellow at tip
                elif jet_position > 0.4:
                    jet_color = self.flame_colors[1]  # Bright orange-yellow
                else:
                    jet_color = self.flame_colors[2]  # Bright orange at base
                
                # Combine factors - MAXIMUM BRIGHTNESS
                intensity = self.jet_brightness[j] * horizontal_fade * tip_boost
                
                # Minimal flickering - stay bright
                flicker = 0.95 + 0.05 * np.sin(2 * np.pi * self.led_flicker_freq[i] * elapsed + self.led_flicker_phase[i])
                flicker *= np.random.uniform(0.98, 1.02)
                
                jet_contrib = jet_color * intensity * flicker
                colors[i] = np.maximum(colors[i], jet_contrib)
        
        return colors
