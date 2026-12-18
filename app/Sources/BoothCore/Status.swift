import Foundation

/// The parts of atem-guard's /status.json the menu bar uses. Every field is optional or
/// defaulted, so a guard that predates a field (or a future one that adds fields) still decodes.
public struct BoothStatus: Decodable, Equatable {
    public var at: String?
    public var atem: Atem?
    public var mixEffects: [MixEffect]
    public var problems: [String]
    public var cameras: [Camera]
    public var fallback: Fallback?

    public struct Atem: Decodable, Equatable { public var connected: Bool? }

    public struct MixEffect: Decodable, Equatable {
        public var me: Int
        public var program: String?
        public var preview: String?
        public var programInput: Int?
        public var previewInput: Int?
    }

    public struct Camera: Decodable, Equatable {
        public var name: String
        public var host: String
        public var input: Int
        public var reachable: Bool?
        public var model: String?
        public var trackingApp: String?
    }

    public struct Fallback: Decodable, Equatable {
        public var mode: String
        public var tracked: String
        public var fallback: String
        public var graceSeconds: Double?
        public var tracking: Tracking
        public var simulating: Bool?
        public var lastEvent: Event?

        public struct Tracking: Decodable, Equatable {
            public var status: String
            public var reachable: Bool?
            public var forSeconds: Int?
            public var simulated: Bool?
        }

        public struct Event: Decodable, Equatable {
            public var at: String
            public var event: String
            public var why: String?
            public var bus: String?
            public var simulated: Bool?
        }
    }

    enum CodingKeys: String, CodingKey { case at, atem, mixEffects, problems, cameras, fallback }

    public init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        at = try c.decodeIfPresent(String.self, forKey: .at)
        atem = try c.decodeIfPresent(Atem.self, forKey: .atem)
        mixEffects = try c.decodeIfPresent([MixEffect].self, forKey: .mixEffects) ?? []
        problems = try c.decodeIfPresent([String].self, forKey: .problems) ?? []
        cameras = try c.decodeIfPresent([Camera].self, forKey: .cameras) ?? []
        fallback = try c.decodeIfPresent(Fallback.self, forKey: .fallback)
    }

    public static func decode(_ data: Data) throws -> BoothStatus {
        try JSONDecoder().decode(BoothStatus.self, from: data)
    }
}
