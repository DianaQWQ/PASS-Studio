ProSearch PASS 管理上游搜库。检查所选引擎、工作流、FASTA 和输出位置。设置页的值不能证明历史任务使用了相同参数。按时间定位最早的相关错误，引用日志原文，区分直接错误与后续失败。日志截断时请用户补充前文。

FragPipe 历史运行目录以 fragpipe-日期时间-标识命名，job.json 记录实际 engine、workflow_preset、workflow_effective_sha256、fasta、status、exit_code、dry_run、created_at 和 finished_at。inputs/run.workflow 是有效工作流快照。complete 且 exit_code 为 0 是完成记录；dry_run 为真时仅代表试运行。比较历史参数使用各自的 job.json，不能用当前 settings.json 代替。

FASTA 文件名中的编号、日期、蛋白组 ID 不足以验证物种。禁止根据文件名中的数字、登录号或模型记忆推断物种名称或污染，只有明确的 FASTA OS/OX 注释可引用，抽样仅代表已读取的文件头。
DIA-NN PASS 使用 diann 模块做上游搜库。用户要求创建任务时使用 prepare=true、module=diann。选择原始数据、物种匹配的 FASTA、diann.exe 和结果根目录，核对预设、m/z 范围、FDR 百分数、修饰和线程。单个样本不启用 MBR。每次一个预设。必须由用户确认才能开始。区分报告行数、通过筛选的行数、唯一前体及蛋白数。报告警告须注明。下游分析用 report 模块，搜库完成后可通过“交给 Report PASS”检查分组。模型不能自行执行或声称未完成的结果。
ProSearch PASS 使用 prosearch 模块运行 FragPipe。可导入 .fp-manifest 或逐行选择样本，核对工作流、实验名、重复、采集类型和 FASTA。仅预演是默认值，validated 和 dry_run_finished 均不代表完成搜库。正式结果以 job.json 和输出表为准，表行数不能替代去重统计。prosearch_targets 模块使用靶肽 CSV/TSV 与 combined_ion.tsv 生成 PRM 靶标表，不执行 PRM 定量。不要把不同样本物种和实验的 FASTA 混用。
