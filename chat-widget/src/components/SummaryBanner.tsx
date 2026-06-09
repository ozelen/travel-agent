import { Box, Button, Card, CardContent, Typography } from "@mui/material";
import RestartAltIcon from "@mui/icons-material/RestartAlt";
import { t } from "../i18n";
import type { ConversationSummary } from "../types/contracts";

export interface SummaryBannerProps {
  summary: ConversationSummary;
  onStartNew?: () => void;
}

export function SummaryBanner({ summary, onStartNew }: SummaryBannerProps) {
  return (
    <Box sx={{ p: { xs: 1.5, sm: 2 } }}>
      <Card
        variant="outlined"
        role="region"
        aria-labelledby="summary-title"
        data-testid="summary"
        sx={{ borderColor: "primary.main" }}
      >
        <CardContent>
          <Typography
            id="summary-title"
            variant="subtitle1"
            component="h2"
            gutterBottom
            sx={{ fontWeight: 700 }}
          >
            {t("summary_title")}
          </Typography>
          <Typography
            variant="body2"
            color="text.primary"
            dir="auto"
            lang={summary.language}
            sx={{ whiteSpace: "pre-wrap", mb: onStartNew ? 1.5 : 0 }}
          >
            {summary.summary_text}
          </Typography>
          {onStartNew ? (
            <Button
              variant="contained"
              size="small"
              startIcon={<RestartAltIcon />}
              onClick={onStartNew}
              data-testid="summary-start-new"
            >
              {t("start_new")}
            </Button>
          ) : null}
        </CardContent>
      </Card>
    </Box>
  );
}
