/**
 * Unicode character names for Python's `\N{...}` escape in the editor. vecdsl-lint resolves every name with Python's
 * unicodedata; the editor carries the names likely in program text and turns any other into U+FFFD, one UTF-16 unit
 * like most named characters, so positions after it stay exact (EMBEDDING.md, section 3).
 */
export const UNICODE_NAMES: Readonly<Record<string, number>> = {
  'NO-BREAK SPACE': 0x00a0,
  'SECTION SIGN': 0x00a7,
  'COPYRIGHT SIGN': 0x00a9,
  'REGISTERED SIGN': 0x00ae,
  'DEGREE SIGN': 0x00b0,
  'PLUS-MINUS SIGN': 0x00b1,
  'MICRO SIGN': 0x00b5,
  'MIDDLE DOT': 0x00b7,
  'MULTIPLICATION SIGN': 0x00d7,
  'DIVISION SIGN': 0x00f7,
  'EN DASH': 0x2013,
  'EM DASH': 0x2014,
  'LEFT SINGLE QUOTATION MARK': 0x2018,
  'RIGHT SINGLE QUOTATION MARK': 0x2019,
  'LEFT DOUBLE QUOTATION MARK': 0x201c,
  'RIGHT DOUBLE QUOTATION MARK': 0x201d,
  'BULLET': 0x2022,
  'HORIZONTAL ELLIPSIS': 0x2026,
  'EURO SIGN': 0x20ac,
  'RIGHTWARDS ARROW': 0x2192,
  'LEFTWARDS ARROW': 0x2190,
  'CHECK MARK': 0x2713,
  'ZERO WIDTH SPACE': 0x200b,
  'NARROW NO-BREAK SPACE': 0x202f,
  'SNOWMAN': 0x2603,
};
