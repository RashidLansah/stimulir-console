declare module 'fast-formula-parser' {
  export interface FormulaCellReference {
    sheet?: string;
    row: number;
    col: number;
    address?: string;
  }

  export interface FormulaRangeReference {
    sheet?: string;
    from: {
      row: number;
      col: number;
    };
    to: {
      row: number;
      col: number;
    };
  }

  export interface FormulaParserOptions {
    onCell?: (ref: FormulaCellReference) => unknown;
    onRange?: (ref: FormulaRangeReference) => unknown[][];
    onVariable?: (name: string, sheet?: string) => unknown;
    functions?: Record<string, (...args: unknown[]) => unknown>;
  }

  export default class FormulaParser {
    constructor(options?: FormulaParserOptions);
    parse(
      formula: string,
      position?: { row: number; col: number; sheet?: string },
      allowArray?: boolean,
    ): unknown;
  }
}
