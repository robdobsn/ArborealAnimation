"""Fountain animation: water rises up center and falls outward."""

from __future__ import annotations

from typing import Any

import numpy as np

from .base import Animation, AnimationMetadata, ParamDef
from .factory import AnimationRegistry


@AnimationRegistry.register
class FountainAnimation(Animation):
    """Fountain effect: water rises up center column then falls outward.
    
    Animation phases:
    1. Fill: Band at bottom grows from 20cm to 1m height
    2. Rise: 1m band moves up center of tree (only inner LEDs)
    3. Fall: Top reaches peak, water falls outward and down
    """
    
    metadata = AnimationMetadata(
        name="fountain",
        description="Water fountain effect rising up center and falling outward",
        parameters={
            "time_between_spouts_s": "Time between water spouts (seconds)",
            "rise_speed_mm_s": "Speed of rising water (mm/s)",
            "fall_speed_mm_s": "Speed of falling water (mm/s)",
            "water_color": "Colour of water (RGB 0-255)",
        },
        param_defs=[
            ParamDef("time_between_spouts_s", "Spout Interval", "float", 0.33, 0.05, 5.0, 0.05, "Time between spouts of water (seconds)"),
            ParamDef("rise_speed_mm_s", "Rise Speed", "float", 800.0, 100.0, 3000.0, 50.0, "Speed of water rising (mm/s)"),
            ParamDef("fall_speed_mm_s", "Fall Speed", "float", 800.0, 100.0, 3000.0, 50.0, "Speed of water falling (mm/s)"),
            ParamDef("water_color", "Water Colour", "color", [0, 255, 255], description="Colour of water"),
        ],
    )
    
    def configure(self, **kwargs: Any) -> None:
        self.rise_speed = float(kwargs.get("rise_speed_mm_s", 800.0))
        self.fall_speed = float(kwargs.get("fall_speed_mm_s", 800.0))
        self.fill_speed = float(kwargs.get("fill_speed_mm_s", 4000.0))
        self.center_radius = float(kwargs.get("center_radius_mm", 400.0))
        self.band_height = float(kwargs.get("band_height_mm", 2000.0))
        self.tail_length = float(kwargs.get("tail_length_mm", 800.0))
        self.sphere_radius = float(kwargs.get("sphere_radius_mm", 2000.0))
        
        # Spout timing
        time_between = float(kwargs.get("time_between_spouts_s", 0.33))
        self.column_spawn_rate = max(0.2, 1.0 / max(0.05, time_between))
        self.tube_spawn_rate = self.column_spawn_rate * 0.67
        
        # Water colour
        water_color_raw = kwargs.get("water_color", [0, 255, 255])
        if isinstance(water_color_raw, (list, tuple)) and len(water_color_raw) == 3:
            base = np.array(water_color_raw, dtype=float) / 255.0
        else:
            base = np.array([0.0, 1.0, 1.0])
        self.base_water_color = base
        
        # Extract coordinates
        self.x = self.led_positions[:, 0]  # x_mm
        self.y = self.led_positions[:, 1]  # y_mm
        self.z = self.led_positions[:, 2]  # z_mm (height)
        
        # Calculate horizontal distance from center for each LED
        self.radius = np.sqrt(self.x**2 + self.y**2)
        
        # Find tree dimensions
        self.z_min = np.min(self.z)
        self.z_max = np.max(self.z)
        self.tree_height = self.z_max - self.z_min
        
        # Sphere constraint for falling drops: radius 2m, top touches tree center top
        # Sphere center is at (0, 0, z_max - sphere_radius)
        self.sphere_center_x = 0.0
        self.sphere_center_y = 0.0
        self.sphere_center_z = self.z_max - self.sphere_radius
        
        # Precompute LED groups:
        # 1. Central column: cylinder radius 400mm, full tree height (rising water)
        self.column_indices = np.where(self.radius <= self.center_radius)[0]
        
        # 2. Outer tube with dome: radius > 400mm, inside 2m sphere (falling water)
        # First, check sphere constraint
        dx = self.x - self.sphere_center_x
        dy = self.y - self.sphere_center_y
        dz = self.z - self.sphere_center_z
        distance_from_sphere_center = np.sqrt(dx**2 + dy**2 + dz**2)
        in_sphere = distance_from_sphere_center <= self.sphere_radius
        
        # Outer tube: outside column AND inside sphere
        outside_column = self.radius > self.center_radius
        self.tube_indices = np.where(outside_column & in_sphere)[0]
        
        # Create continuous upward flowing drops with water colors (no bands/rings)
        # Each column LED can have a drop moving through it
        self.column_rise_positions = np.full(len(self.column_indices), np.nan, dtype=float)
        self.column_rise_active = np.zeros(len(self.column_indices), dtype=bool)
        # Water-themed colors derived from user colour
        self.water_colors = np.array([
            np.clip(base + np.array([0.3, 0.3, 0.3]), 0.0, 1.0),
            np.clip(base * 1.1, 0.0, 1.0),
            base,
            base * 0.9,
            np.clip(base + np.array([0.1, 0.1, 0.3]), 0.0, 1.0),
            np.clip(base + np.array([0.15, 0.15, 0.15]), 0.0, 1.0),
        ])
        self.column_rise_colors = np.zeros((len(self.column_indices), 3), dtype=float)
        
        # Drop parameters for rising water
        self.rise_drop_radius = 150.0  # mm - LEDs within this distance light up
        
        # Falling water: when rings reach top, create falling drops in the tube
        # Each tube LED can be assigned a falling drop with its own start time
        self.tube_fall_positions = np.full(len(self.tube_indices), np.nan, dtype=float)  # Current Z position
        self.tube_fall_active = np.zeros(len(self.tube_indices), dtype=bool)  # Is this drop falling?
        # Random RGB colors for each falling drop (will be set when drop starts)
        self.tube_fall_colors = np.zeros((len(self.tube_indices), 3), dtype=float)
    
    def update(self, elapsed: float, dt: float) -> np.ndarray:
        # Return RGB colors for each LED instead of just intensity
        colors = np.zeros((len(self.z), 3), dtype=float)
        
        # === PART 1: Rising drops in column (continuous, colored) ===
        distance_moved_up = dt * self.rise_speed
        
        # Update existing rising drops
        for i in range(len(self.column_indices)):
            if self.column_rise_active[i]:
                self.column_rise_positions[i] += distance_moved_up
                
                # Deactivate drop if it reaches tree top
                if self.column_rise_positions[i] > self.z_max:
                    self.column_rise_active[i] = False
                    self.column_rise_positions[i] = np.nan
        
        # Continuously start new rising drops at bottom
        for i in range(len(self.column_indices)):
            if not self.column_rise_active[i]:
                # Randomly start new drops at steady rate
                if np.random.random() < self.column_spawn_rate * dt:
                    self.column_rise_active[i] = True
                    self.column_rise_positions[i] = self.z_min
                    # Pick random water color
                    color_idx = np.random.randint(0, len(self.water_colors))
                    self.column_rise_colors[i] = self.water_colors[color_idx]
        
        # Light column LEDs based on proximity to rising drops
        for i, col_idx in enumerate(self.column_indices):
            if not self.column_rise_active[i]:
                continue
            
            drop_z = self.column_rise_positions[i]
            led_z = self.z[col_idx]
            
            # Check if this LED is close to the drop position
            distance = abs(led_z - drop_z)
            if distance <= self.rise_drop_radius:
                # Fade based on distance from drop center
                fade = 1.0 - (distance / self.rise_drop_radius)
                drop_color = self.column_rise_colors[i] * fade
                colors[col_idx] = np.maximum(colors[col_idx], drop_color)
        
        # Continuously start new falling drops
        # This creates a constant stream of falling water
        for j in range(len(self.tube_indices)):
            if not self.tube_fall_active[j]:
                # Randomly start inactive tube LEDs falling at a steady rate
                if np.random.random() < self.tube_spawn_rate * dt:
                    self.tube_fall_active[j] = True
                    self.tube_fall_positions[j] = self.z_max
                    # Colour from water colour with slight variation
                    self.tube_fall_colors[j] = np.clip(
                        self.base_water_color + np.random.uniform(-0.15, 0.15, 3), 0.0, 1.0
                    )
        
        # === PART 2: Falling drops in tube ===
        distance_moved_down = dt * self.fall_speed
        
        for i, tube_idx in enumerate(self.tube_indices):
            if not self.tube_fall_active[i]:
                continue
            
            # Update falling position
            self.tube_fall_positions[i] -= distance_moved_down
            
            # Check if drop reached bottom
            if self.tube_fall_positions[i] < self.z_min:
                # Deactivate this drop
                self.tube_fall_active[i] = False
                self.tube_fall_positions[i] = np.nan
                continue
            
            # Light tube LED if drop is near its position with tail fade
            led_z = self.z[tube_idx]
            drop_z = self.tube_fall_positions[i]
            
            # Check if LED is within tail length below the drop front
            distance_below_drop = drop_z - led_z
            
            if 0 <= distance_below_drop <= self.tail_length:
                # Fade based on distance below drop
                fade = 1.0 - (distance_below_drop / self.tail_length)
                # Apply the drop's random color with fade
                drop_color = self.tube_fall_colors[i] * fade
                colors[tube_idx] = np.maximum(colors[tube_idx], drop_color)
        
        # Return RGB colors (shape: n_leds x 3)
        return colors
