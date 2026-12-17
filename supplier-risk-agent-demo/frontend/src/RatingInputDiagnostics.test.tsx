import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import RatingInputDiagnostics, { parseRatingInputIssues } from "./RatingInputDiagnostics";

describe("primary scoring input correction",()=>{
  it("shows exact missing and invalid fields without suggesting fake zero or false",()=>{
    const issues=parseRatingInputIssues([{field_path:"external.count",expected_type:"number",reason:"FIELD_REQUIRED"},{field_path:"financial.flag",expected_type:"boolean",reason:"FIELD_TYPE_INVALID"}]);
    const html=renderToStaticMarkup(<RatingInputDiagnostics issues={issues}/>);
    for(const text of ["external.count","缺少必需值","有限数值","financial.flag","真实布尔值","实际值类型或有限性不正确","不要将未知值改填0或false"])expect(html).toContain(text);
    expect(html).not.toContain("授信已批准");
  });
  it("ignores malformed error payloads and does not fabricate diagnostics for older services",()=>{
    expect(parseRatingInputIssues(null)).toEqual([]);expect(parseRatingInputIssues({field_path:"bad"})).toEqual([]);
    expect(parseRatingInputIssues([null,{}, {field_path:{},expected_type:"number",reason:"FIELD_REQUIRED"},{field_path:"x",expected_type:"object",reason:"FIELD_REQUIRED"}])).toEqual([]);
    expect(renderToStaticMarkup(<RatingInputDiagnostics issues={[]}/>)).toBe("");
  });
  it("explains governed type errors separately from uncovered bins",()=>{
    const issues=parseRatingInputIssues([{field_path:"enterprise_risk.state",expected_type:"scalar",reason:"NO_MATCHING_BIN"},
      {field_path:"enterprise_risk.amount",expected_type:"number",reason:"FIELD_TYPE_INVALID"}]);
    expect(issues).toHaveLength(2);
    const html=renderToStaticMarkup(<RatingInputDiagnostics issues={issues}/>);
    expect(html).toContain("未命中已配置分箱");expect(html).toContain("文本、有限JSON数值或布尔枚举");
    expect(html).toContain("不接受数字字符串或布尔值");expect(html).toContain("主评分校验");
  });
});
