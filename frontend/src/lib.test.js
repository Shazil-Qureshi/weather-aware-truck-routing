import { describe, expect, it } from 'vitest';
import { cumulativeMiles, formatDuration, interp, truckPositionAt } from './lib';

describe('interp', () => {
  it('interpolates and clamps', () => {
    expect(interp([0, 10], [0, 100], 5)).toBe(50);
    expect(interp([0, 10], [0, 100], -1)).toBe(0);
    expect(interp([0, 10], [0, 100], 11)).toBe(100);
  });
});

describe('truckPositionAt', () => {
  const geometry = [[-97, 35], [-96, 35], [-95, 35]];
  const route = {
    geometry,
    checkpoints: [
      { mile: 0, hours_from_departure: 0 },
      { mile: 113, hours_from_departure: 2 },
    ],
  };
  const cum = cumulativeMiles(geometry);

  it('waits before departure and parks after arrival', () => {
    expect(truckPositionAt(route, cum, -1).status).toBe('waiting');
    expect(truckPositionAt(route, cum, 5)).toMatchObject({ status: 'arrived', position: [-95, 35] });
  });

  it('is half-way at half time', () => {
    const { position, status } = truckPositionAt(route, cum, 1);
    expect(status).toBe('driving');
    expect(position[0]).toBeCloseTo(-96, 1);
  });
});

it('formats durations', () => {
  expect(formatDuration(3 * 3600 + 5 * 60)).toBe('3h 05m');
});
