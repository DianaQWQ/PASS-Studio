# Nine-quadrant labels must come from the significant side of each omics axis.
source(file.path("R", "graph_joint.R"))

shared <- list(joint = data.frame(
  gene = LETTERS[1:8],
  pro_fc = c(3, 2, 10, 1, 0.4, 1, 0.3, 0.2),
  ace_fc = c(4, 5, 10, 1, 1.1, 2, 0.3, 0.2),
  pro_p = c(0.01, 0.2, 0.2, 0.001, 0.01, 0.2, 0.01, 0.2),
  ace_p = c(0.2, 0.01, 0.2, 0.001, 0.2, 0.01, 0.01, 0.2),
  stringsAsFactors = FALSE
))
settings <- list(up_fc = 1.5, down_fc = 0.667,
                 p_threshold = 0.05, label_count = 1L)
result <- graph_joint_nine_quadrant(shared, settings)
labeled <- result$data$gene[nzchar(result$data$label)]
stopifnot(setequal(labeled, c("A", "B", "E", "F", "G")))
stopifnot(!any(result$data$label[result$data$quadrant == "Mid_Mid"] != ""))
stopifnot(result$summary$value[result$summary$metric == "labeled_genes"] == "5")
cat("Nine-quadrant significant-label selection passed\n")
