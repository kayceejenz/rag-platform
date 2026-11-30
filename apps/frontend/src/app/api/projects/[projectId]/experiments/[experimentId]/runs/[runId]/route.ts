import { NextResponse } from 'next/server';
import { getAuthUser } from '@/lib/api/auth';
import { backendFetch } from '@/lib/api/backend';
import { apiError, proxyResponse } from '@/lib/api/proxy-response';

type P = {
	params: Promise<{
		projectId: string;
		experimentId: string;
		runId: string;
	}>;
};

export async function GET(request: Request, { params }: P) {
	const u = await getAuthUser();
	if (!u)
		return NextResponse.json(
			{ error: 'Unauthorized' },
			{ status: 401 },
		);
	try {
		const { projectId, experimentId, runId } = await params;
		const query = new URLSearchParams();
		const supplied = new URL(request.url).searchParams;
		for (const key of ['offset', 'limit', 'variant_run_id', 'case_id']) {
			const value = supplied.get(key);
			if (value !== null) query.set(key, value);
		}
		return proxyResponse(
			await backendFetch(
				u.accessToken,
				`/projects/${projectId}/experiments/${experimentId}/runs/${runId}?${query}`,
			),
		);
	} catch (e) {
		return apiError(e);
	}
}
