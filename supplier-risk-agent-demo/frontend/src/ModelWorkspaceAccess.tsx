export default function ModelWorkspaceAccess({ canSimulate, canManage, canReview }: {
  canSimulate: boolean; canManage: boolean; canReview: boolean;
}) {
  return <section className="model-workspace-access" aria-label="当前模型操作权限">
    <strong>当前身份可用操作</strong>
    <ul>
      <li>模型结果与证据：可查看</li>
      <li>指标影响模拟：{canSimulate ? "可运行" : "无运行权限"}</li>
      <li>模型配置：{canManage ? "可保存治理草稿" : "只读"}</li>
      <li>独立复核：{canReview ? "可复核他人提交" : "无复核权限"}</li>
    </ul>
    <p>{canManage ? "配置修改须先保存草稿，再提交独立复核；保存和模拟不会替换已发布模型。" : "配置字段只读。如需调整，请由具备模型管理权限的人员保存草稿并提交独立复核。"}
      {canReview && "复核仍需满足变更状态与证据门禁，不能批准自己创建的变更。"}</p>
  </section>;
}
