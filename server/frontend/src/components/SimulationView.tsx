import { useRef, useEffect, useMemo } from 'react';
import { Canvas, useFrame } from '@react-three/fiber';
import { OrbitControls } from '@react-three/drei';
import * as THREE from 'three';
import { Badge } from 'react-bootstrap';
import type { SimulationData } from '../hooks/useSimulationStream';

interface LedPointCloudProps {
  data: SimulationData;
  pointSize: number;
}

/** The actual Three.js point cloud, rendered inside a Canvas. */
function LedPointCloud({ data, pointSize }: LedPointCloudProps) {
  const pointsRef = useRef<THREE.Points>(null);
  const colorAttrRef = useRef<THREE.BufferAttribute>(null);

  const geometry = useMemo(() => {
    const geo = new THREE.BufferGeometry();
    if (data.positions && data.numLeds > 0) {
      geo.setAttribute('position', new THREE.BufferAttribute(data.positions, 3));
      // Initialise colours to dim white
      const colors = new Float32Array(data.numLeds * 3);
      colors.fill(0.1);
      const colorAttr = new THREE.BufferAttribute(colors, 3);
      geo.setAttribute('color', colorAttr);
    }
    return geo;
  }, [data.positions, data.numLeds]);

  // Update colours when new frame arrives
  useEffect(() => {
    if (!data.colors || !geometry.attributes.color) return;
    const attr = geometry.attributes.color as THREE.BufferAttribute;
    const dst = attr.array as Float32Array;
    const src = data.colors;
    const len = Math.min(dst.length, src.length);
    for (let i = 0; i < len; i++) {
      dst[i] = src[i];
    }
    attr.needsUpdate = true;
    colorAttrRef.current = attr;
  }, [data.colorVersion, data.colors, geometry]);

  // Keep the render loop alive even when no new data (for orbit control smoothness)
  useFrame(() => {
    // Intentionally empty — useFrame keeps the render loop going
  });

  const material = useMemo(() => {
    return new THREE.PointsMaterial({
      size: pointSize,
      vertexColors: true,
      sizeAttenuation: true,
      transparent: true,
      opacity: 0.9,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
  }, [pointSize]);

  if (!data.positions || data.numLeds === 0) return null;

  return <points ref={pointsRef} geometry={geometry} material={material} />;
}

interface SimulationViewProps {
  data: SimulationData;
}

/** Full 3D simulation viewer with orbit controls, grid, and status HUD. */
export default function SimulationView({ data }: SimulationViewProps) {
  // Compute a reasonable camera position from the point cloud bounds
  const { cameraPosition, targetPosition } = useMemo(() => {
    if (!data.positions || data.numLeds === 0) {
      return { cameraPosition: [0, 2000, 5000] as const, targetPosition: [0, 1500, 0] as const };
    }
    let minY = Infinity, maxY = -Infinity;
    let minX = Infinity, maxX = -Infinity;
    let minZ = Infinity, maxZ = -Infinity;
    for (let i = 0; i < data.numLeds; i++) {
      const x = data.positions[i * 3];
      const y = data.positions[i * 3 + 1];
      const z = data.positions[i * 3 + 2];
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
      if (z < minZ) minZ = z;
      if (z > maxZ) maxZ = z;
    }
    const cx = (minX + maxX) / 2;
    const cy = (minY + maxY) / 2;
    const cz = (minZ + maxZ) / 2;
    const extent = Math.max(maxX - minX, maxY - minY, maxZ - minZ, 1000);
    return {
      cameraPosition: [cx + extent * 1.2, cy + extent * 0.3, cz + extent * 1.2] as const,
      targetPosition: [cx, cy, cz] as const,
    };
  }, [data.positions, data.numLeds]);

  return (
    <div style={{ width: '100%', height: '100%', position: 'relative', background: '#0a0a0a' }}>
      <Canvas
        camera={{
          position: [cameraPosition[0], cameraPosition[1], cameraPosition[2]],
          fov: 50,
          near: 10,
          far: 100000,
        }}
        gl={{ antialias: true, alpha: false }}
        style={{ width: '100%', height: '100%' }}
      >
        <color attach="background" args={['#0a0a0a']} />
        <ambientLight intensity={0.3} />

        <LedPointCloud data={data} pointSize={40} />

        <OrbitControls
          target={[targetPosition[0], targetPosition[1], targetPosition[2]]}
          enableDamping
          dampingFactor={0.1}
          rotateSpeed={0.5}
          panSpeed={0.8}
          zoomSpeed={1.2}
          minDistance={100}
          maxDistance={50000}
        />

        {/* Ground plane grid at Y=0 */}
        <gridHelper args={[10000, 20, '#333333', '#1a1a1a']} />

        {/* Axis helper */}
        <axesHelper args={[500]} />
      </Canvas>

      {/* HUD overlay */}
      <div
        style={{
          position: 'absolute',
          top: 8,
          left: 8,
          display: 'flex',
          gap: 6,
          flexWrap: 'wrap',
          pointerEvents: 'none',
        }}
      >
        <Badge bg={data.connected ? 'success' : 'danger'}>
          {data.connected ? 'Connected' : 'Disconnected'}
        </Badge>
        {data.numLeds > 0 && (
          <Badge bg="info">{data.numLeds} LEDs</Badge>
        )}
        {data.mode && (
          <Badge bg="secondary">{data.mode}</Badge>
        )}
        {data.animationName && (
          <Badge bg="primary">{data.animationName}</Badge>
        )}
      </div>

      {/* No data message */}
      {data.connected && data.numLeds === 0 && (
        <div
          style={{
            position: 'absolute',
            top: '50%',
            left: '50%',
            transform: 'translate(-50%, -50%)',
            color: '#888',
            textAlign: 'center',
            pointerEvents: 'none',
          }}
        >
          <p style={{ fontSize: '1.2em' }}>No LED positions available</p>
          <p style={{ fontSize: '0.9em' }}>
            Run the locate pipeline to generate <code>led_positions.csv</code>
          </p>
        </div>
      )}
    </div>
  );
}
