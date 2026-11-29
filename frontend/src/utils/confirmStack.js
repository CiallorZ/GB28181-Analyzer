// ConfirmDialog 实例共享的打开栈（模块级单例）。
// 多个确认框同时存在时（如 TasksView 的 purgeNotice 与 confirmState），
// 只有最后挂载的（栈顶）响应 ESC 与 Tab 焦点陷阱，避免一次按键同时取消两个框。
export const confirmDialogStack = []
