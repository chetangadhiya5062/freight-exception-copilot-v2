import js from "@eslint/js";
import reactHooks from "eslint-plugin-react-hooks";
import globals from "globals";
import tseslint from "typescript-eslint";

// Rule 1 (money is never a JS number) and rule 7 (document text is data, never markup).
// The UI never needs to parse a number, so these are banned in all of src/.
export const restricted = [
  {
    selector: "CallExpression[callee.name='Number']",
    message: "Number() is banned: money and quantities stay the API's strings (rule 1).",
  },
  {
    selector: "CallExpression[callee.name=/^parse(Float|Int)$/]",
    message: "parseFloat/parseInt are banned: money stays the API's string (rule 1).",
  },
  {
    selector: "CallExpression[callee.object.name='Number'][callee.property.name=/^parse(Float|Int)$/]",
    message: "Number.parseFloat/parseInt are banned: money stays the API's string (rule 1).",
  },
  {
    selector: "UnaryExpression[operator='+']",
    message: "Unary + converts to a number: banned (rule 1).",
  },
  {
    selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']",
    message: "dangerouslySetInnerHTML is banned: document and tool text is data (rule 7).",
  },
];

export default tseslint.config(
  { ignores: ["dist", "node_modules"] },
  js.configs.recommended,
  ...tseslint.configs.recommended,
  reactHooks.configs.flat.recommended,
  {
    files: ["src/**/*.{ts,tsx}"],
    languageOptions: { globals: globals.browser },
    rules: { "no-restricted-syntax": ["error", ...restricted] },
  },
  {
    files: ["*.config.{js,ts}"],
    languageOptions: { globals: globals.node },
  },
);
