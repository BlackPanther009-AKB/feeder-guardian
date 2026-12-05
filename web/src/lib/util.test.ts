// The site must show the same rounded figure as README.md (Python rounds half to even).
import { describe, expect, it } from "vitest";
import { int, roundHalfEven } from "./util";

describe("roundHalfEven", () => {
  it("rounds exact halves to the even neighbour, like Python's format()", () => {
    expect(roundHalfEven(4252.5)).toBe(4252);
    expect(roundHalfEven(4253.5)).toBe(4254);
    expect(roundHalfEven(12555.5)).toBe(12556);
    expect(roundHalfEven(2.5)).toBe(2);
    expect(roundHalfEven(-2.5)).toBe(-2);
    expect(roundHalfEven(-3.5)).toBe(-4);
    expect(roundHalfEven(1.25, 1)).toBe(1.2);
  });
  it("rounds everything else normally", () => {
    expect(roundHalfEven(0.7)).toBe(1);
    expect(roundHalfEven(4252.51)).toBe(4253);
    expect(roundHalfEven(9.38365, 1)).toBe(9.4);
  });
  it("formats the median of 1,000 summers as the report does", () => {
    expect(int(4252.5)).toBe("4,252");
    expect(int(34240.5)).toBe("34,240");
    expect(int(null)).toBe("n/a");
  });
});
