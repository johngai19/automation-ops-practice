# caseops.platform

贯穿案例的平台集合，收纳跨角色复用的插件与组件。当前内容：

| 组件 | 类型 | 用途 |
|---|---|---|
| `caseops_name` | 过滤器插件 | 由业务键与环境名推导确定性资源名，如 `caseapp-prod` |

集合以源码目录形式随配套仓库分发，`ansible.cfg` 的 `collections_path`
指向 `ansible/collections` 后即可按全限定名引用：
`{{ 'caseapp' | caseops.platform.caseops_name('prod') }}`。
