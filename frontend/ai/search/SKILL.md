ProSearch PASS 管理上游搜库。检查所选引擎、工作流、FASTA 和输出位置。设置页的值不能证明历史任务使用了相同参数。按时间定位最早的相关错误，引用日志原文，区分直接错误与后续失败。日志截断时请用户补充前文。

FragPipe 历史运行目录以 fragpipe-日期时间-标识命名，job.json 记录实际 engine、workflow_preset、workflow_effective_sha256、fasta、status、exit_code、dry_run、created_at 和 finished_at。inputs/run.workflow 是有效工作流快照。complete 且 exit_code 为 0 是完成记录；dry_run 为真时仅代表试运行。比较历史参数使用各自的 job.json，不能用当前 settings.json 代替。

FASTA 文件名中的编号、日期、蛋白组 ID 不足以验证物种。禁止根据文件名中的数字、登录号或模型记忆推断物种名称或污染，只有明确的 FASTA OS/OX 注释可引用，抽样仅代表已读取的文件头。
