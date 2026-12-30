package org.ftn.vecDSL.coverage;

import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Collection;
import java.util.stream.Collectors;

/** Links into the public Capability Matrix, whose address holds the engines and constructs it shows. */
public final class CapabilityMatrix {

	public static final String SITE = "https://evolvec.github.io/vecDSL/";

	private CapabilityMatrix() {
	}

	/** The matrix with only the vendor's column and with the constructs (ids of the coverage index) marked. */
	public static String link(String vendor, Collection<String> constructs) {
		return SITE + "#engines=" + vendor + "&constructs=" + constructs.stream()
				.map(construct -> URLEncoder.encode(construct, StandardCharsets.UTF_8)).collect(Collectors.joining(","));
	}
}
