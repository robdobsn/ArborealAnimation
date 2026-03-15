#!/usr/bin/env python3
"""
Art-Net Test Script
Sends Art-Net DMX packets to a Teensy 4.1 over UDP
"""

import socket
import struct
import time
import argparse


class ArtNetSender:
    """Simple Art-Net DMX packet sender"""
    
    ARTNET_PORT = 6454
    ARTNET_HEADER = b'Art-Net\x00'
    OPCODE_DMX = 0x5000
    PROTOCOL_VERSION = 14
    LEDS_PER_UNIVERSE = 170  # 512 DMX channels / 3 (RGB) = 170 LEDs
    
    def __init__(self, target_ip):
        self.target_ip = target_ip
        self.sequences = {}  # Track sequence per universe
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        
    def send_dmx(self, universe, dmx_data):
        """
        Send Art-Net DMX packet
        
        Args:
            universe: Art-Net universe number
            dmx_data: List or bytes of DMX values (0-255), max 512 channels
        """
        if len(dmx_data) > 512:
            dmx_data = dmx_data[:512]
            
        # Pad to even length
        if len(dmx_data) % 2:
            dmx_data = list(dmx_data) + [0]
        
        # Get or initialize sequence for this universe
        if universe not in self.sequences:
            self.sequences[universe] = 0
            
        # Build Art-Net packet
        packet = bytearray()
        packet.extend(self.ARTNET_HEADER)                    # 8 bytes: "Art-Net\0"
        packet.extend(struct.pack('<H', self.OPCODE_DMX))    # 2 bytes: OpCode (little-endian)
        packet.extend(struct.pack('>H', self.PROTOCOL_VERSION))  # 2 bytes: Protocol version (big-endian)
        packet.append(self.sequences[universe])               # 1 byte: Sequence
        packet.append(0)                                     # 1 byte: Physical
        packet.extend(struct.pack('<H', universe))           # 2 bytes: Universe (little-endian)
        packet.extend(struct.pack('>H', len(dmx_data)))      # 2 bytes: Length (big-endian)
        packet.extend(dmx_data)                              # DMX data
        
        # Send packet
        self.sock.sendto(packet, (self.target_ip, self.ARTNET_PORT))
        
        # Increment sequence counter for this universe
        self.sequences[universe] = (self.sequences[universe] + 1) % 256
    
    def send_all_strips(self, led_data, num_strips=4):
        """
        Send LED data across multiple universes and strips
        
        Args:
            led_data: 2D list [strip][led] where each led is (r, g, b) tuple
            num_strips: Number of LED strips (default 4)
        """
        for strip_num in range(num_strips):
            if strip_num >= len(led_data):
                continue
                
            strip_leds = led_data[strip_num]
            num_leds = len(strip_leds)
            
            # Calculate universes needed for this strip
            universes_per_strip = (num_leds + self.LEDS_PER_UNIVERSE - 1) // self.LEDS_PER_UNIVERSE
            
            for univ_idx in range(universes_per_strip):
                # Calculate universe number
                universe = strip_num * universes_per_strip + univ_idx
                
                # Get LED range for this universe
                start_led = univ_idx * self.LEDS_PER_UNIVERSE
                end_led = min(start_led + self.LEDS_PER_UNIVERSE, num_leds)
                
                # Build DMX data for this universe
                dmx_data = []
                for i in range(start_led, end_led):
                    r, g, b = strip_leds[i]
                    dmx_data.extend([r, g, b])
                
                # Send this universe
                self.send_dmx(universe, dmx_data)
                
                # Small delay to prevent UDP buffer overflow
                time.sleep(0.0005)  # 0.5ms delay between universes
        
    def close(self):
        """Close the socket"""
        self.sock.close()


def test_rainbow(artnet, num_leds=2000, num_strips=4):
    """Send a rainbow pattern across all strips"""
    print(f"Sending rainbow pattern to {artnet.target_ip}...")
    print(f"  {num_strips} strips x {num_leds} LEDs = {num_strips * num_leds} total LEDs")
    
    for offset in range(256):
        # Generate LED data for all strips
        led_data = []
        for strip in range(num_strips):
            strip_leds = []
            for i in range(num_leds):
                # Create RGB rainbow effect with offset per strip
                hue = (i + offset + strip * 64) % 256
                if hue < 85:
                    r, g, b = 255 - hue * 3, hue * 3, 0
                elif hue < 170:
                    hue -= 85
                    r, g, b = 0, 255 - hue * 3, hue * 3
                else:
                    hue -= 170
                    r, g, b = hue * 3, 0, 255 - hue * 3
                
                strip_leds.append((r, g, b))
            led_data.append(strip_leds)
        
        # Send all strips
        artnet.send_all_strips(led_data, num_strips)
        time.sleep(0.05)  # 20 FPS
        
        if offset % 32 == 0:
            print(f"Frame {offset}/255")


def test_simple(artnet, num_leds=2000, num_strips=4):
    """Send simple test patterns"""
    print(f"Sending test patterns to {artnet.target_ip}...")
    print(f"  {num_strips} strips x {num_leds} LEDs = {num_strips * num_leds} total LEDs")
    
    # Test each strip individually
    for strip in range(num_strips):
        print(f"\nTesting strip {strip} (Pin {[2, 14, 7, 8][strip]})...")
        
        # All red on this strip
        print("  Red...")
        led_data = []
        for s in range(num_strips):
            if s == strip:
                led_data.append([(255, 0, 0)] * num_leds)
            else:
                led_data.append([(0, 0, 0)] * num_leds)
        
        for _ in range(20):
            artnet.send_all_strips(led_data, num_strips)
            time.sleep(0.05)
        
        # All off
        led_data = [[(0, 0, 0)] * num_leds for _ in range(num_strips)]
        for _ in range(10):
            artnet.send_all_strips(led_data, num_strips)
            time.sleep(0.05)
    
    # All strips together
    print("\nAll strips together...")
    
    colors = [
        ("Red", (255, 0, 0)),
        ("Green", (0, 255, 0)),
        ("Blue", (0, 0, 255)),
        ("White", (255, 255, 255))
    ]
    
    for color_name, color in colors:
        print(f"  {color_name}...")
        led_data = [[color] * num_leds for _ in range(num_strips)]
        for _ in range(20):
            artnet.send_all_strips(led_data, num_strips)
            time.sleep(0.05)
    
    # All off
    print("  Off...")
    led_data = [[(0, 0, 0)] * num_leds for _ in range(num_strips)]
    for _ in range(20):
        artnet.send_all_strips(led_data, num_strips)
        time.sleep(0.05)


def test_first_leds(artnet, num_leds=100):
    """Test just the first LEDs on strip 0"""
    print(f"Testing first {num_leds} LEDs on Strip 0 (Pin 2)...")
    
    colors = [
        ("Red", (255, 0, 0)),
        ("Green", (0, 255, 0)),
        ("Blue", (0, 0, 255)),
        ("White", (255, 255, 255)),
        ("Yellow", (255, 255, 0)),
        ("Cyan", (0, 255, 255)),
        ("Magenta", (255, 0, 255))
    ]
    
    for color_name, color in colors:
        print(f"  {color_name}...")
        
        # Build DMX data for just these LEDs
        dmx_data = []
        for i in range(num_leds):
            dmx_data.extend(color)
        
        # Send universe 0 (first 170 LEDs of strip 0)
        for _ in range(30):
            artnet.send_dmx(0, dmx_data)
            time.sleep(0.05)
    
    # All off
    print("  Off...")
    dmx_data = [0, 0, 0] * num_leds
    for _ in range(30):
        artnet.send_dmx(0, dmx_data)
        time.sleep(0.05)


def main():
    parser = argparse.ArgumentParser(description='Send Art-Net test data to Teensy 4.1')
    parser.add_argument('ip', help='IP address of Teensy 4.1')
    parser.add_argument('-l', '--leds', type=int, default=2000, help='LEDs per strip (default: 2000, max: 2000)')
    parser.add_argument('-s', '--strips', type=int, default=4, help='Number of strips (default: 4, max: 4)')
    parser.add_argument('-t', '--test', choices=['simple', 'rainbow', 'continuous', 'first'], 
                        default='simple', help='Test pattern to send (default: simple)')
    
    args = parser.parse_args()
    
    # Validate arguments
    if args.leds > 2000:
        print("Warning: Limiting LEDs to 2000 per strip")
        args.leds = 2000
    if args.strips > 4:
        print("Warning: Limiting strips to 4")
        args.strips = 4
    
    print(f"Art-Net Test Sender")
    print(f"Target: {args.ip}:{ArtNetSender.ARTNET_PORT}")
    
    if args.test == 'first':
        print(f"Test: first 100 LEDs only")
    else:
        print(f"Configuration: {args.strips} strips x {args.leds} LEDs/strip = {args.strips * args.leds} total LEDs")
        
        # Calculate universes
        universes_per_strip = (args.leds + ArtNetSender.LEDS_PER_UNIVERSE - 1) // ArtNetSender.LEDS_PER_UNIVERSE
        total_universes = universes_per_strip * args.strips
        print(f"Art-Net: {total_universes} universes ({universes_per_strip} per strip)")
        print(f"Test: {args.test}")
    
    print()
    
    artnet = ArtNetSender(args.ip)
    
    try:
        if args.test == 'first':
            test_first_leds(artnet, 100)
        elif args.test == 'simple':
            test_simple(artnet, args.leds, args.strips)
        elif args.test == 'rainbow':
            test_rainbow(artnet, args.leds, args.strips)
        elif args.test == 'continuous':
            print("Sending continuous rainbow (Ctrl+C to stop)...")
            while True:
                test_rainbow(artnet, args.leds, args.strips)
        
        print("\nTest complete!")
        
    except KeyboardInterrupt:
        print("\nStopped by user")
    finally:
        artnet.close()


if __name__ == '__main__':
    main()
