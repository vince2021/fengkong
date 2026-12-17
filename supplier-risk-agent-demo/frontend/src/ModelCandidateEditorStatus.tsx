export default function ModelCandidateEditorStatus({ selected, dirty, stale, status }: {
  selected: boolean; dirty: boolean; stale: boolean; status?: string;
}) {
  let title = "正在设计新候选";
  let detail = "保存后生成草稿，再运行候选比较并提交独立审核。";
  if (selected && status !== "draft") {
    title = "候选已送审或结束，配置只读";
    detail = "后续操作基于已保存且已验证的配置；修改须新建候选，不能覆盖原审批与证据。";
  } else if (selected && stale) {
    title = "记录已更新，请重新核对";
    detail = "当前编辑版本与列表版本不同，不能直接覆盖保存、运行比较或送审。重新载入会清空本地未保存修改。";
  } else if (selected && dirty) {
    title = "有未保存的候选修改";
    detail = "先保存并重新评估，再运行候选比较和送审；系统不会把旧配置当作当前修改提交。保存会清除既有比较及相关验证绑定，须重新生成适用证据。";
  } else if (selected) {
    title = "草稿已保存，尚未送审";
    detail = "比较和送审使用此草稿的已保存配置；没有修改时无需重复保存，避免清除已有比较证据。";
  }
  return <div className="model-candidate-editor-status" role="status"><strong>{title}</strong><p>{detail}</p></div>;
}
