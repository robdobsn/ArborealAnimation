"""Fire animation: tree appears to be burning with flickering flames."""

from __future__ import annotations

from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry


@AnimationRegistry.register
class FireAnimation(Animation):
    """Fire effect: flames rise from bottom with flickering colors.
    
    Creates realistic fire with:
    - Hot colors (red, orange, yellow, white)
    - Flames rising from bottom
    - Random flickering and intensity variation
    - Diminishing intensity as flames rise
    """
    
    metadata = AnimationMetadata(
        name="fire",
        description="Burning fire effect with flickering flames rising from bottom",
        parameters={
            "base_height_mm": "Height of constant fire base (mm)",
            "licking_flame_volume": "Volume of licking flames (0-1)",
            "licking_flame_height_mm": "Height of licking flames (mm)",
            "base_color": "Base colour of fire (RGB 0-255)",
        },
        param_defs=[
            ParamDef("base_height_mm", "Core Fire Height", "float", 800.0, 100.0, 4000.0, 50.0, "Height of core fire at base of tree (mm)"),
            ParamDef("licking_flame_volume", "Flame Volume", "float", 0.5, 0.0, 1.0, 0.05, "Volume of licking flames"),
            ParamDef("licking_flame_height_mm", "Flame Height", "float", 800.0, 200.0, 3000.0, 50.0, "Height of licking flames (mm)"),
            ParamDef("base_color", "Fire Colour", "color", [255, 128, 0], description="Base colour of fire"),
        ],
    )
    
    def configure(self, **kwargs: Any) -> None:
        self.base_height = float(kwargs.get("base_height_mm", 800.0))
        licking_volume = float(kwargs.get("licking_flame_volume", 0.5))
        licking_height = float(kwargs.get("licking_flame_height_mm", 800.0))
        base_color_raw = kwargs.get("base_color", [255, 128, 0])
        self.flame_speed = float(kwargs.get("flame_speed_mm_s", 600.0))
        self.flicker_speed = float(kwargs.get("flicker_speed", 10.0))
        
        # Extract coordinates
        self.x = self.led_positions[:, 0]
        self.y = self.led_positions[:, 1]
        self.z = self.led_positions[:, 2]
        
        # Find tree dimensions
        self.z_min = np.min(self.z)
        self.z_max = np.max(self.z)
        self.tree_height = self.z_max - self.z_min
        
        # Parse base colour and derive fire palette (hot to cool)
        if isinstance(base_color_raw, (list, tuple)) and len(base_color_raw) == 3:
            base = np.array(base_color_raw, dtype=float) / 255.0
        else:
            base = np.array([1.0, 0.5, 0.0])
        
        self.fire_colors = np.array([
            np.clip(base * 1.5 + np.array([0.2, 0.2, 0.0]), 0.0, 1.0),
            np.clip(base * 1.3 + np.array([0.1, 0.1, 0.0]), 0.0, 1.0),
            np.clip(base * 1.15 + np.array([0.05, 0.05, 0.0]), 0.0, 1.0),
            np.clip(base, 0.0, 1.0),
            base * 0.85,
            base * 0.7,
            base * 0.55,
            base * 0.4,
            base * 0.28,
            base * 0.18,
        ])
        
        # Jet / licking-flame colours derived from base
        self.jet_colors = np.array([
            np.clip(base * 1.4 + np.array([0.15, 0.15, 0.0]), 0.0, 1.0),
            np.clip(base * 1.2 + np.array([0.05, 0.05, 0.0]), 0.0, 1.0),
            np.clip(base, 0.0, 1.0),
            base * 0.7,
        ])
        
        # Assign each LED a base flicker frequency and phase
        np.random.seed(42)
        self.led_flicker_freq = np.random.uniform(0.8, 1.2, len(self.z)) * self.flicker_speed
        self.led_flicker_phase = np.random.uniform(0, 2 * np.pi, len(self.z))
        
        # Assign each LED a color from the fire palette based on height
        self.led_base_colors = np.zeros((len(self.z), 3), dtype=float)
        for i in range(len(self.z)):
            height_ratio = (self.z[i] - self.z_min) / self.tree_height
            color_idx = int(height_ratio * (len(self.fire_colors) - 1))
            color_idx = min(color_idx, len(self.fire_colors) - 1)
            self.led_base_colors[i] = self.fire_colors[color_idx]
        
        # Licking flames — volume controls count and spread
        self.num_flames = max(10, int(10 + licking_volume * 190))
        min_flame_h = max(200.0, licking_height * 0.4)
        self.flame_positions = np.random.uniform(self.z_min, self.z_min + self.base_height, self.num_flames)
        self.flame_active = np.ones(self.num_flames, dtype=bool)
        self.flame_intensity = np.random.uniform(0.85, 1.0, self.num_flames)
        self.flame_heights = np.random.uniform(min_flame_h, max(min_flame_h + 1, licking_height), self.num_flames)
        self.flame_widths = np.random.uniform(200.0, 400.0, self.num_flames)
        self.flame_x_offset = np.random.uniform(-600.0, 600.0, self.num_flames)
        self.flame_y_offset = np.random.uniform(-600.0, 600.0, self.num_flames)
        
        # Flame jets — also scaled by volume
        self.jet_speed = 1500.0
        self.spawn_rate = max(0.5, 0.5 + licking_volume * 7.5)
        self.num_jets = max(5, int(5 + licking_volume * 25))
        self.jet_positions = np.full(self.num_jets, self.z_min)
        self.jet_active = np.zeros(self.num_jets, dtype=bool)
        self.jet_max_height = np.zeros(self.num_jets)
        self.jet_width = np.zeros(self.num_jets)
        self.jet_x_offset = np.zeros(self.num_jets)
        self.jet_y_offset = np.zeros(self.num_jets)
        self.jet_brightness = np.ones(self.num_jets)
    
    def update(self, elapsed: float, dt: float) -> np.ndarray:
        colors = np.zeros((len(self.z), 3), dtype=float)
        
        # Part 1: Base fire (constant hot zone at bottom) - VERY BRIGHT with dynamic upper edge
        for i in range(len(self.z)):
            # Create dynamic upper edge using multiple sine waves at different frequencies
            # This creates a realistic flame edge that reaches higher and falls back
            wave1 = np.sin(2 * np.pi * 0.5 * elapsed + self.x[i] * 0.01 + self.y[i] * 0.01)
            wave2 = np.sin(2 * np.pi * 0.8 * elapsed + self.x[i] * 0.015)
            wave3 = np.sin(2 * np.pi * 1.2 * elapsed + self.y[i] * 0.012)
            # Combine waves for varying height (0 to 400mm variation)
            height_variation = (wave1 + wave2 * 0.7 + wave3 * 0.5) / 2.2 * 400.0
            dynamic_base_height = self.base_height + height_variation
            
            # Check if LED is within the dynamic base fire zone
            height_above_min = self.z[i] - self.z_min
            if height_above_min <= dynamic_base_height:
                # Full brightness in the core (below 70% of base height)
                if height_above_min < self.base_height * 0.7:
                    # Calculate flickering intensity using sine wave
                    flicker = 0.85 + 0.15 * np.sin(2 * np.pi * self.led_flicker_freq[i] * elapsed + self.led_flicker_phase[i])
                    # Add some randomness
                    flicker *= np.random.uniform(0.95, 1.05)
                    flicker = max(0.8, min(1.0, flicker))  # Never below 80% brightness
                    colors[i] = self.led_base_colors[i] * flicker
                else:
                    # Transitional zone at the edge - intensity falls off smoothly
                    edge_position = (height_above_min - self.base_height * 0.7) / (dynamic_base_height - self.base_height * 0.7 + 1.0)
                    edge_intensity = 1.0 - edge_position * 0.5  # Fade from 100% to 50%
                    
                    flicker = 0.85 + 0.15 * np.sin(2 * np.pi * self.led_flicker_freq[i] * elapsed + self.led_flicker_phase[i])
                    flicker *= np.random.uniform(0.95, 1.05)
                    flicker = max(0.5, min(1.0, flicker * edge_intensity))
                    colors[i] = self.led_base_colors[i] * flicker
        
        # Part 2: Rising flame tongues (torching/candling effect)
        distance_moved = dt * self.flame_speed
        
        for f in range(self.num_flames):
            if not self.flame_active[f]:
                continue
            
            # Move flame upward (torching)
            self.flame_positions[f] += distance_moved
            
            # Randomly change flame height and width for dancing effect
            if np.random.random() < dt * 5:  # Change 5 times per second
                self.flame_heights[f] = np.random.uniform(500.0, 1200.0)
                self.flame_widths[f] = np.random.uniform(200.0, 400.0)
            
            # Fade flame intensity as it rises (VERY minimal fade)
            height_above_base = self.flame_positions[f] - (self.z_min + self.base_height)
            if height_above_base > 0:
                fade_factor = 1.0 - (height_above_base / (self.tree_height * 2.5))  # Almost no fade
                self.flame_intensity[f] = max(0.5, fade_factor)  # Never below 50%
            
            # Deactivate flame if it fades out or reaches top
            if self.flame_intensity[f] <= 0.0 or self.flame_positions[f] > self.z_max:
                self.flame_active[f] = False
                # Restart at bottom with new random position
                self.flame_positions[f] = self.z_min + np.random.uniform(0, self.base_height)
                self.flame_intensity[f] = np.random.uniform(0.85, 1.0)
                self.flame_x_offset[f] = np.random.uniform(-600.0, 600.0)
                self.flame_y_offset[f] = np.random.uniform(-600.0, 600.0)
                self.flame_active[f] = True
            
            # Light LEDs in flame shape (tapered vertically like a candle flame)
            flame_base_z = self.flame_positions[f]
            flame_top_z = flame_base_z + self.flame_heights[f]
            
            for i in range(len(self.z)):
                led_z = self.z[i]
                
                # Check if LED is within vertical extent of flame
                if led_z < flame_base_z or led_z > flame_top_z:
                    continue
                
                # Calculate position within flame (0 at base, 1 at tip)
                flame_position = (led_z - flame_base_z) / self.flame_heights[f]
                
                # Flames expand outward as they rise (wider at top than bottom)
                # Start narrow, expand to 2x width, then taper slightly at the very top
                if flame_position < 0.7:
                    # Expand from 1x to 2x width
                    expand_factor = 1.0 + flame_position * 1.4
                else:
                    # Slight taper at the very tip
                    expand_factor = 2.4 - (flame_position - 0.7) * 1.0
                flame_width_at_height = self.flame_widths[f] * expand_factor
                
                # Flame center drifts outward as it rises (moves away from vertical)
                drift_factor = flame_position * flame_position  # Quadratic drift (more at top)
                # Drift direction based on initial offset
                drift_direction_x = self.flame_x_offset[f] / (abs(self.flame_x_offset[f]) + 1.0)
                drift_direction_y = self.flame_y_offset[f] / (abs(self.flame_y_offset[f]) + 1.0)
                drift_amount = 300.0 * drift_factor  # Up to 300mm drift at the top
                flame_center_x = self.flame_x_offset[f] + drift_direction_x * drift_amount
                flame_center_y = self.flame_y_offset[f] + drift_direction_y * drift_amount
                
                # Check horizontal distance from drifting flame center
                dx = self.x[i] - flame_center_x
                dy = self.y[i] - flame_center_y
                horizontal_dist = np.sqrt(dx**2 + dy**2)
                
                if horizontal_dist > flame_width_at_height:
                    continue
                
                # Calculate flame intensity at this position
                # Hotter in center, cooler at edges
                horizontal_fade = 1.0 - (horizontal_dist / flame_width_at_height)
                
                # Color changes with height — derived from base colour
                if flame_position < 0.3:
                    flame_color = self.jet_colors[0]  # Hottest
                elif flame_position < 0.6:
                    flame_color = self.jet_colors[1]  # Mid
                else:
                    flame_color = self.jet_colors[2]  # Base
                
                # Combine all factors - MAXIMUM BRIGHTNESS
                intensity = self.flame_intensity[f] * horizontal_fade * (1.0 - flame_position * 0.05)  # Almost no position fade
                
                # Add aggressive flickering - but keep it bright
                flicker = 0.85 + 0.15 * np.sin(2 * np.pi * self.led_flicker_freq[i] * elapsed + self.led_flicker_phase[i])
                flicker *= np.random.uniform(0.95, 1.05)  # Add randomness
                
                flame_contrib = flame_color * intensity * flicker
                colors[i] = np.maximum(colors[i], flame_contrib)
        
        # Part 3: Flame jets (licking flames shooting up from base)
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
            for i in range(len(self.z)):
                led_z = self.z[i]
                
                # Check if LED is within vertical extent of jet
                if led_z < jet_base_z or led_z > jet_top_z:
                    continue
                
                # Position within jet (0 at base, 1 at tip)
                jet_position = (led_z - jet_base_z) / max(jet_length, 1.0)
                
                # Jet tapers slightly toward tip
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
                    jet_color = self.jet_colors[0]  # Bright yellow at tip
                elif jet_position > 0.4:
                    jet_color = self.jet_colors[1]  # Bright orange-yellow
                else:
                    jet_color = self.jet_colors[2]  # Bright orange at base
                
                # Combine factors - MAXIMUM BRIGHTNESS
                intensity = self.jet_brightness[j] * horizontal_fade * tip_boost
                
                # Minimal flickering - stay bright
                flicker = 0.95 + 0.05 * np.sin(2 * np.pi * self.led_flicker_freq[i] * elapsed + self.led_flicker_phase[i])
                flicker *= np.random.uniform(0.98, 1.02)
                
                jet_contrib = jet_color * intensity * flicker
                colors[i] = np.maximum(colors[i], jet_contrib)
        
        return colors
